//! Optional Windows x64 renderer markers, enabled only in a test build.
//! One QPC reading and a nonblocking slot reservation per marker. No frame content.
//! Version 2 adds FIFO stages 10–12 to the original display and swapchain stages.
//! Version 3 adds first encodes (13) and redraws (14) of a current guest frame.
//! Version 4 tags FIFO events with the device slot. IDs 15-22 mark wake request,
//! notification, empty wait, wait return, execution read and dispatch return,
//! other command reads and display dispatch return.

use std::ffi::c_void;
use std::mem::size_of;
use std::os::windows::io::{FromRawHandle, OwnedHandle};
use std::sync::OnceLock;
use std::sync::atomic::{AtomicU64, Ordering};

const N: usize = 65536;

#[repr(C)]
struct Slot {
    tick: AtomicU64,
    stamp: AtomicU64,
}

#[repr(C)]
struct Ring {
    frequency: i64,
    version: u32,
    capacity: u32,
    count: AtomicU64,
    events: [Slot; N],
}

const _: () = assert!(size_of::<Ring>() == 24 + 16 * N);
static RING: OnceLock<Option<(OwnedHandle, &'static Ring)>> = OnceLock::new();

#[link(name = "kernel32")]
unsafe extern "system" {
    fn CreateFileMappingW(
        file: isize,
        attributes: *mut c_void,
        protect: u32,
        high: u32,
        low: u32,
        name: *const u16,
    ) -> *mut c_void;
    fn GetLastError() -> u32;
    fn MapViewOfFile(
        handle: *mut c_void,
        access: u32,
        high: u32,
        low: u32,
        bytes: usize,
    ) -> *mut c_void;
    fn QueryPerformanceCounter(tick: *mut i64) -> i32;
    fn QueryPerformanceFrequency(freq: *mut i64) -> i32;
}

fn create(version: u32) -> Option<(OwnedHandle, &'static Ring)> {
    let mut frequency = 0;
    // SAFETY: frequency points to writable LARGE_INTEGER storage.
    if unsafe { QueryPerformanceFrequency(&mut frequency) } == 0 || frequency <= 0 {
        return None;
    }
    let name = format!("Local\\VPhoneLiteStages-{}\0", std::process::id());
    let wide: Vec<u16> = name.encode_utf16().collect();
    let bytes = u32::try_from(size_of::<Ring>()).ok()?;
    // SAFETY: pagefile-backed, read/write, process-local handle. The nul-terminated
    // name is alive throughout the call. Reject existing sections before mapping.
    let (raw, error) = unsafe {
        let raw = CreateFileMappingW(-1, std::ptr::null_mut(), 4, 0, bytes, wide.as_ptr());
        (raw, GetLastError())
    };
    if raw.is_null() {
        return None;
    }
    // SAFETY: the call succeeded and we own the handle it returned.
    let handle = unsafe { OwnedHandle::from_raw_handle(raw) };
    if error == 183 {
        return None;
    }
    // SAFETY: a new zeroed page-aligned section exactly large enough for Ring.
    // File mapping views remain mapped until unmapped or process exit. Keep this
    // single mapping for process lifetime. All live producers use atomic fields.
    let view = unsafe { MapViewOfFile(raw, 2, 0, 0, size_of::<Ring>()) }.cast::<Ring>();
    if view.is_null() {
        return None;
    }
    // SAFETY: all-zero is valid for the integer and atomic fields. Initialize
    // the immutable header before publishing the shared reference in RING.
    let ring = unsafe {
        (*view).frequency = frequency;
        (*view).capacity = u32::try_from(N).ok()?;
        (*view).version = version;
        &*view
    };
    Some((handle, ring))
}

pub(crate) fn install() {
    let version = match std::env::var("VPHONE_LITE_STAGES").as_deref() {
        Ok("1") => 1,
        Ok("2") => 2,
        Ok("3") => 3,
        Ok("4") => 4,
        _ => return,
    };
    if RING.get_or_init(|| create(version)).is_some() {
        reims_vgpu_core::trace::install_lite_stage(record);
    }
}

fn record(stage: u8, slot: u32) {
    let Some(Some((_, ring))) = RING.get() else {
        return;
    };
    let last = match ring.version {
        1 => 9,
        2 => 12,
        3 => 14,
        _ => 22,
    };
    if stage > last {
        return;
    }
    let mut tick = 0;
    // SAFETY: tick points to writable LARGE_INTEGER storage.
    if unsafe { QueryPerformanceCounter(&mut tick) } == 0 {
        return;
    }
    let Ok(time) = u64::try_from(tick) else {
        return;
    };
    let index = ring.count.fetch_add(1, Ordering::Relaxed);
    let offset = usize::try_from(index).unwrap_or(0) & (N - 1);
    let marker = if ring.version == 4 {
        // Preserve invalid slot IDs as invalid, never alias them onto slot zero.
        (u64::from(slot.min(255)) << 8) | u64::from(stage)
    } else {
        u64::from(stage)
    };
    let Some(slot) = ring.events.get(offset) else {
        return;
    };
    // If a writer was suspended for a full lap, never pair its old tick with
    // another writer's newer stamp. Drop the conflicting record without waiting.
    // A busy stamp has stage zero and fails the reader's validation.
    let tag_bits = if ring.version == 4 { 16 } else { 8 };
    let reservation = index.wrapping_add(1) << tag_bits;
    let old = slot.stamp.load(Ordering::Relaxed);
    if old >= reservation || (old != 0 && old & 255 == 0) {
        return;
    }
    if slot
        .stamp
        .compare_exchange(old, reservation, Ordering::Acquire, Ordering::Relaxed)
        .is_err()
    {
        return;
    }
    slot.tick.store(time, Ordering::Relaxed);
    // The reader rejects partially published and overwritten slots.
    slot.stamp.store(reservation | marker, Ordering::Release);
}
