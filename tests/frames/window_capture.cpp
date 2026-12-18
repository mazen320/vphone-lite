// Windows x64 pacing diagnostic for one verified QEMU SDL window. Only
// dimensions, capture timestamps and aggregate change counts leave this process.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <dwmapi.h>
#include <d3d11.h>
#include <windows.graphics.capture.interop.h>
#include <windows.graphics.directx.direct3d11.interop.h>
#include <winrt/Windows.Foundation.h>
#include <winrt/Windows.Graphics.Capture.h>
#include <winrt/Windows.Graphics.DirectX.Direct3D11.h>
#include <algorithm>
#include <charconv>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cwchar>
#include <memory>
#include <string_view>
#include <vector>

namespace {
using winrt::Windows::Graphics::SizeInt32;
namespace dx = winrt::Windows::Graphics::DirectX;
using namespace winrt::Windows::Graphics::Capture;
using winrt::check_hresult;
using winrt::com_ptr;
using Clock = std::chrono::steady_clock;

void require(bool ok, const char *reason) {
    if (!ok) throw reason;
}

template<class T>
T decimal(std::string_view input) {
    T value = 0;
    const char *end = input.data() + input.size();
    auto result = std::from_chars(input.data(), end, value, 10);
    require(result.ec == std::errc{} && result.ptr == end && value > 0,
            "Expected positive decimal arguments");
    return value;
}

struct Target {
    DWORD pid;
    HWND window;
    winrt::handle process;
    DWORD thread;
    RECT client{};

    Target(DWORD id, HWND hwnd)
        : pid(id), window(hwnd),
          process(OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, FALSE, pid)),
          thread(GetWindowThreadProcessId(window, nullptr)) {
        wchar_t path[32768];
        DWORD length = ARRAYSIZE(path);
        require(process && QueryFullProcessImageNameW(process.get(), 0, path, &length),
                "Cannot verify the process");
        auto name = std::wcsrchr(path, L'\\');
        require(name && !_wcsicmp(name + 1, L"qemu-system-aarch64.exe"), "Expected ARM64 QEMU");
        require(thread && GetClientRect(window, &client) && client.right > 0 && client.bottom > 0,
                "Invalid QEMU window");
        check();
    }

    void check() const {
        DWORD owner = 0, cloaked = 0;
        wchar_t cls[64];
        RECT current{};
        require(WaitForSingleObject(process.get(), 0) == WAIT_TIMEOUT &&
                GetWindowThreadProcessId(window, &owner) == thread && owner == pid &&
                GetAncestor(window, GA_ROOT) == window &&
                GetClassNameW(window, cls, ARRAYSIZE(cls)) && !std::wcscmp(cls, L"SDL_app") &&
                IsWindowVisible(window) && !IsIconic(window) &&
                SUCCEEDED(DwmGetWindowAttribute(window, DWMWA_CLOAKED, &cloaked, sizeof(cloaked))) &&
                !cloaked && GetClientRect(window, &current) && EqualRect(&current, &client),
                "Expected a stable, visible SDL window owned by the supplied QEMU process");
    }
};

// Reuse one staging texture for just the central rectangle. Retain only the
// previous grid of BGR triples, with no alpha, cursor or desktop samples.
struct Sampler {
    struct Pixel { unsigned char b, g, r; };
    static constexpr UINT step = 3;
    D3D11_BOX roi;
    com_ptr<ID3D11Texture2D> staging;
    std::vector<Pixel> previous;

    Sampler(ID3D11Device *device, SizeInt32 size) {
        const UINT w = size.Width, h = size.Height;
        roi = {w * 15 / 100, h * 23 / 100, 0, w * 85 / 100, h * 77 / 100, 1};
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width = roi.right - roi.left;
        desc.Height = roi.bottom - roi.top;
        desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
        desc.Format = DXGI_FORMAT_B8G8R8A8_UNORM;
        desc.Usage = D3D11_USAGE_STAGING;
        desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        check_hresult(device->CreateTexture2D(&desc, nullptr, staging.put()));
        previous.resize(((desc.Width + step - 1) / step) * ((desc.Height + step - 1) / step));
    }

    int compare(ID3D11DeviceContext *context, Direct3D11CaptureFrame const& frame) {
        using Access = ::Windows::Graphics::DirectX::Direct3D11::IDirect3DDxgiInterfaceAccess;
        auto surface = frame.Surface().as<Access>();
        com_ptr<ID3D11Texture2D> texture;
        check_hresult(surface->GetInterface(__uuidof(ID3D11Texture2D), texture.put_void()));
        D3D11_TEXTURE2D_DESC desc{};
        texture->GetDesc(&desc);
        require(desc.Width >= roi.right && desc.Height >= roi.bottom &&
                desc.Format == DXGI_FORMAT_B8G8R8A8_UNORM && desc.SampleDesc.Count == 1,
                "Unexpected capture texture");
        context->CopySubresourceRegion(staging.get(), 0, 0, 0, 0, texture.get(), 0, &roi);
        D3D11_MAPPED_SUBRESOURCE data{};
        check_hresult(context->Map(staging.get(), 0, D3D11_MAP_READ, 0, &data));
        int changed = 0;
        size_t i = 0;
        for (UINT y = 0; y < roi.bottom - roi.top; y += step) {
            auto row = static_cast<unsigned char const *>(data.pData) + size_t(y) * data.RowPitch;
            for (UINT x = 0; x < roi.right - roi.left; x += step) {
                auto p = row + 4 * x;
                Pixel &old = previous[i++];
                changed += std::abs(p[0] - old.b) >= 12 || std::abs(p[1] - old.g) >= 12 ||
                           std::abs(p[2] - old.r) >= 12;
                old = {p[0], p[1], p[2]};
            }
        }
        context->Unmap(staging.get(), 0);
        return changed;
    }
};

void capture(Target const& target, std::chrono::seconds duration, bool fast) {
    LARGE_INTEGER frequency{};
    require(QueryPerformanceFrequency(&frequency) && frequency.QuadPart > 0, "QPC unavailable");
    require(GraphicsCaptureSession::IsSupported(), "Windows graphics capture unavailable");
    com_ptr<ID3D11Device> device;
    com_ptr<ID3D11DeviceContext> context;
    check_hresult(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr,
                  D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION,
                  device.put(), nullptr, context.put()));
    com_ptr<::IInspectable> wrapped;
    check_hresult(CreateDirect3D11DeviceFromDXGIDevice(device.as<IDXGIDevice>().get(), wrapped.put()));
    auto graphics = wrapped.as<dx::Direct3D11::IDirect3DDevice>();
    auto factory = winrt::get_activation_factory<GraphicsCaptureItem, IGraphicsCaptureItemInterop>();
    GraphicsCaptureItem item{nullptr};
    target.check();
    check_hresult(factory->CreateForWindow(target.window, winrt::guid_of<GraphicsCaptureItem>(),
                                          winrt::put_abi(item)));
    const auto size = item.Size();
    require(size.Width > 0 && size.Height > 0 &&
            size.Width <= D3D11_REQ_TEXTURE2D_U_OR_V_DIMENSION &&
            size.Height <= D3D11_REQ_TEXTURE2D_U_OR_V_DIMENSION, "Invalid capture dimensions");
    Sampler sampler(device.get(), size);
    auto pool = Direct3D11CaptureFramePool::CreateFreeThreaded(
        graphics, dx::DirectXPixelFormat::B8G8R8A8UIntNormalized, 3, size);
    auto session = pool.CreateCaptureSession(item);
    session.IsCursorCaptureEnabled(false);
    if (fast) {
        auto options = session.try_as<IGraphicsCaptureSession5>();
        require(bool(options), "1 ms capture interval unavailable on this version of Windows");
        constexpr auto interval = std::chrono::milliseconds(1);
        options.MinUpdateInterval(interval);
        require(options.MinUpdateInterval() == interval, "Requested capture interval unavailable");
    }

    // The free-threaded callbacks only signal events. In-flight callbacks
    // retain their own handles even after revocation. A single consumer drains
    // the pool so coalesced notifications never compare a frame twice.
    auto arrived = std::make_shared<winrt::handle>(CreateEventW(nullptr, FALSE, FALSE, nullptr));
    auto closed = std::make_shared<winrt::handle>(CreateEventW(nullptr, TRUE, FALSE, nullptr));
    require(*arrived && *closed, "Cannot create capture events");
    auto onClosed = item.Closed(winrt::auto_revoke, [closed](auto const&, auto const&) noexcept {
        SetEvent(closed->get());
    });
    auto onFrame = pool.FrameArrived(winrt::auto_revoke, [arrived](auto const&, auto const&) noexcept {
        SetEvent(arrived->get());
    });
    HANDLE signals[] = {closed->get(), target.process.get(), arrived->get()};
    target.check();
    session.StartCapture();
    auto deadline = Clock::now() + duration;  // Also bound startup without any frames.
    int64_t last = 0;
    while (Clock::now() < deadline) {
        auto left = std::chrono::ceil<std::chrono::milliseconds>(deadline - Clock::now()).count();
        auto timeout = static_cast<DWORD>(std::clamp<int64_t>(left, 0, 100));
        DWORD result = WaitForMultipleObjects(ARRAYSIZE(signals), signals, FALSE, timeout);
        require(result == WAIT_OBJECT_0 + 2 || result == WAIT_TIMEOUT, "Capture interrupted");
        target.check();
        while (Clock::now() < deadline) {
            auto frame = pool.TryGetNextFrame();
            if (!frame) break;
            auto stamp = frame.SystemRelativeTime().count();
            auto content = frame.ContentSize();
            require(content.Width == size.Width && content.Height == size.Height, "Window resized");
            require(stamp > 0 && stamp >= last, "Invalid capture timestamp");
            if (stamp == last) {
                frame.Close();
                continue;
            }
            int changed = sampler.compare(context.get(), frame);
            frame.Close();
            if (!last) {
                deadline = Clock::now() + duration;
                require(std::printf("ready %lld %d %d\n", frequency.QuadPart, size.Width, size.Height) > 0,
                        "Cannot write ready record");
                changed = -1;
            }
            require(std::printf("sample %lld %d %zu\n", stamp, changed, sampler.previous.size()) > 0 &&
                    std::fflush(stdout) == 0, "Cannot write sample");
            last = stamp;
        }
    }
    target.check();
    onFrame.revoke();
    onClosed.revoke();
    session.Close();
    pool.Close();
}
} // namespace

int main(int argc, char **argv) {
    try {
        bool fast = argc == 5 && std::string_view(argv[4]) == "--1ms";
        require(argc == 4 || fast, "Usage: window-capture PID HWND SECONDS [--1ms]");
        auto seconds = decimal<unsigned>(argv[3]);
        require(seconds <= 120, "Expected 1 to 120 seconds");
        Target target(decimal<DWORD>(argv[1]), reinterpret_cast<HWND>(decimal<uintptr_t>(argv[2])));
        winrt::init_apartment(winrt::apartment_type::multi_threaded);
        capture(target, std::chrono::seconds(seconds), fast);
        winrt::uninit_apartment();
        return 0;
    } catch (const char *reason) {
        std::fprintf(stderr, "%s\n", reason);
    } catch (winrt::hresult_error const& error) {
        std::fprintf(stderr, "Window capture failed (HRESULT 0x%08X)\n", unsigned(error.code().value));
    } catch (...) {
        std::fputs("Window capture failed\n", stderr);
    }
    return 1;
}
