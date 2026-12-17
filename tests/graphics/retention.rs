//! Offscreen pipeline churn benchmark for the vphone-windows Metal translator.
//! Takes the upstream runtime_examples fixture assembled to AIR bitcode and a working-set size.
//! No display, phone, Apple tools or proprietary assets. See README for build instructions.

use metal2vulkan::{
    library::Library,
    metal::{BlendFactor, PixelFormat, PrimitiveType, TextureUsage},
    pipeline::{ColorAttachmentDescriptor, RenderPipelineDescriptor, StageSource},
};
use metal2vulkan_runtime::{
    BlitOption, ClearColor, CommandBufferStatus, Device, LoadAction, Origin, PipelineOptions,
    RenderPassDescriptor, ResourceOptions, Size, StoreAction, TextureDescriptor,
};
use std::time::{Duration, Instant};

const SIDE: u64 = 64;
const BYTES: u64 = SIDE * SIDE * 4;
const BATCH: usize = 16;
type Result<T> = std::result::Result<T, Box<dyn std::error::Error>>;

// Vary independent color and alpha blend factors. The same two shaders serve all variants.
fn attachment(key: usize) -> ColorAttachmentDescriptor {
    use BlendFactor::*;
    let factors = [
        One,
        Zero,
        SourceAlpha,
        OneMinusSourceAlpha,
        DestinationAlpha,
        OneMinusDestinationAlpha,
        SourceColor,
        OneMinusSourceColor,
    ];
    let mut a = ColorAttachmentDescriptor::new(PixelFormat::RGBA8Unorm);
    a.blending_enabled = true;
    a.source_rgb_blend_factor = factors[key % 8];
    a.destination_rgb_blend_factor = factors[key / 8 % 8];
    a.source_alpha_blend_factor = factors[key / 64 % 4];
    a.destination_alpha_blend_factor = factors[key / 256];
    a
}

// No random crate or platform-dependent seed. All cache sizes see identical draws.
fn order(count: usize, round: usize) -> Vec<usize> {
    let mut keys: Vec<usize> = (0..count).collect();
    let mut value = 0x962f1973u32 ^ round as u32;
    for i in (1..count).rev() {
        value ^= value << 13;
        value ^= value >> 17;
        value ^= value << 5;
        keys.swap(i, value as usize % (i + 1));
    }
    keys
}

fn main() -> Result<()> {
    if std::env::var("VPHONE_CREATION_CACHE").as_deref() == Ok("1024")
        && option_env!("VPHONE_PROBE_METADATA") != Some("yes")
    {
        return Err("rebuild the benchmark with --metadata first".into());
    }
    let mut args = std::env::args().skip(1);
    let bytes = std::fs::read(args.next().ok_or("AIR bitcode path required")?)?;
    let count: usize = args.next().ok_or("working set required")?.parse()?;
    if !(1..=1024).contains(&count) {
        return Err("invalid working set".into());
    }
    let cap: usize = std::env::var("M2V_KEPT_PIPELINES")?.parse()?;
    let gpu = Device::system_default()?;
    let lib = gpu.new_library_with_compile_library(Library::from_air(&bytes)?);
    let v = lib.new_function_with_name("colored_vertex")?;
    let f = lib.new_function_with_name("colored_fragment")?;
    let mut desc = RenderPipelineDescriptor::new(StageSource::Function(v.function_descriptor()));
    desc.fragment = Some(StageSource::Function(f.function_descriptor()));

    // One triangle crossing the center over a nonzero clear color. Draws overlap.
    let buffer = |values: &[f32]| {
        let data: Vec<_> = values.iter().flat_map(|v| v.to_le_bytes()).collect();
        gpu.new_buffer_with_bytes(&data, ResourceOptions::shared())
    };
    let pos = buffer(&[-0.9, 0.8, 0.9, 0.8, 0.0, -0.9])?;
    let rgba = buffer(&[0.75, 0.5, 0.25, 0.625].repeat(3))?;
    let mut image = TextureDescriptor::texture_2d(PixelFormat::RGBA8Unorm, SIDE, SIDE, false);
    image.usage = TextureUsage::RENDER_TARGET;
    image.resource_options = ResourceOptions::private();
    let texture = gpu.new_texture(&image)?;
    let mut pass = RenderPassDescriptor::new();
    let target = &mut pass.color_attachments[0];
    target.texture = Some(texture.clone());
    target.load_action = LoadAction::Clear;
    target.clear_color = ClearColor::new(0., 0., 1., 1.);
    target.store_action = StoreAction::Store;
    let out = gpu.new_buffer(BYTES, ResourceOptions::shared())?;
    let queue = gpu.new_command_queue()?;

    for round in 0..4 {
        let mut checksum = 0xcbf29ce484222325u64;
        let mut draw_seen = false;
        let tasks = order(count, round);
        let prior = gpu.work_counts();
        let start = Instant::now();
        for batch in tasks.chunks(BATCH) {
            let commands = queue.command_buffer()?;
            let mut encoder = commands.render_command_encoder(&pass)?;
            encoder.set_vertex_buffer(Some(&pos), 0, 0)?;
            encoder.set_vertex_buffer(Some(&rgba), 0, 1)?;
            for key in batch {
                desc.color_attachments[0] = Some(attachment(*key));
                let state = gpu.new_render_pipeline_state(&desc, &PipelineOptions::default())?;
                encoder.set_render_pipeline_state(&state)?;
                encoder.draw_primitives(PrimitiveType::Triangle, 0, 3, 1, 0)?;
            }
            encoder.end_encoding()?;
            let mut blit = commands.blit_command_encoder()?;
            blit.copy_from_texture_to_buffer(
                &texture,
                0,
                0,
                Origin::new(0, 0, 0),
                Size::new(SIDE, SIDE, 1),
                &out,
                0,
                SIDE * 4,
                BYTES,
                BlitOption::None,
            )?;
            blit.end_encoding()?;
            commands.commit()?;
            commands
                .wait_until_completed_for(Duration::from_secs(30))
                .map_err(|_| "GPU command buffer timed out")?;
            if commands.status() != CommandBufferStatus::Completed {
                return Err(format!("GPU command failed: {:?}", commands.error()).into());
            }
            let ptr = out.contents().ok_or("missing readback storage")?;
            // SAFETY: out is a live BYTES-sized shared buffer. Its only GPU writer finished.
            let pixels = unsafe { std::slice::from_raw_parts(ptr.as_ptr(), BYTES as usize) };
            if pixels[..4] != [0, 0, 255, 255] {
                return Err("the untouched corner changed".into());
            }
            draw_seen |= pixels.chunks_exact(4).any(|p| p != [0, 0, 255, 255]);
            for &byte in pixels {
                checksum = (checksum ^ u64::from(byte)).wrapping_mul(0x100000001b3);
            }
        }
        let micros = start.elapsed().as_micros();
        let end = gpu.work_counts();
        if !draw_seen {
            return Err("no rendered pixels detected".into());
        }
        let made = end.variant_pipelines_made - prior.variant_pipelines_made;
        let reused = end.variants_taken_back - prior.variants_taken_back;
        let driver_ns = end.render_pipeline_create_nanos - prior.render_pipeline_create_nanos;
        let read_ns = end.shader_cache_read_nanos - prior.shader_cache_read_nanos;
        println!(
            "{cap},{count},{round},{micros},{made},{reused},{driver_ns},{read_ns},{checksum:016x}"
        );
    }
    Ok(())
}
