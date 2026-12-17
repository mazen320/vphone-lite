// Test-only Vulkan layer, Windows x64. Timestamp queue presentation calls
// in process memory. No pixels, filenames, handles or guest data are recorded.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#define VK_NO_PROTOTYPES
#ifndef _M_X64
#error Build this layer in a Visual Studio x64 developer shell.
#endif
#include <vulkan/vk_layer.h>
#include <cstdio>
#include <cstring>
#include <map>
#include <mutex>

namespace {
struct Record {
    int64_t start, end;
    int32_t result;
    uint32_t generation;
};
struct Timeline {
    int64_t frequency;
    uint32_t version, capacity;
    volatile LONG64 count;
    Record records[16384];
};
static_assert(sizeof(Record) == 24 && offsetof(Timeline, records) == 24);
struct Trace {
    HANDLE mapping = nullptr;
    Timeline *data = nullptr;
    std::mutex mutex;
    VkSwapchainKHR previous = VK_NULL_HANDLE;
    uint32_t generation = 0;

    Trace() {
        wchar_t name[80];
        swprintf_s(name, L"Local\\VPhoneLiteFrames-%lu", GetCurrentProcessId());
        mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE,
                                     0, sizeof(Timeline), name);
        if (!mapping || GetLastError() == ERROR_ALREADY_EXISTS) return;
        data = static_cast<Timeline *>(MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, sizeof(Timeline)));
        if (data) {
            LARGE_INTEGER freq;
            QueryPerformanceFrequency(&freq);
            data->frequency = freq.QuadPart;
            data->capacity = ARRAYSIZE(data->records);
            data->version = 2;
        }
    }
    ~Trace() {
        if (data) UnmapViewOfFile(data);
        if (mapping) CloseHandle(mapping);
    }
    void push(Record event, VkSwapchainKHR chain) {
        if (!data) return;
        std::lock_guard<std::mutex> lock(mutex);
        // Use a sequence number to flag stream changes without exposing handles.
        if (previous != chain) {
            previous = chain;
            ++generation;
        }
        event.generation = chain ? generation : 0;
        data->records[data->count % ARRAYSIZE(data->records)] = event;
        InterlockedIncrement64(&data->count);
    }
};

struct Instance {
    VkInstance handle;
    PFN_vkGetInstanceProcAddr get;
    PFN_GetPhysicalDeviceProcAddr physical;
    PFN_vkDestroyInstance destroy;
};
struct Device {
    PFN_vkGetDeviceProcAddr get;
    PFN_vkDestroyDevice destroy;
    PFN_vkQueuePresentKHR present;
};
// The loader supplies the same dispatch key for a device and its queues,
// and likewise for an instance and its physical devices.
std::mutex guard;
std::map<void *, Instance> instances;
std::map<void *, Device> devices;

void *key(const void *handle) {
    void *dispatch;
    memcpy(&dispatch, handle, sizeof(dispatch));
    return dispatch;
}
template<class T>
T lookup(std::map<void *, T>& table, const void *handle, bool remove = false) {
    std::lock_guard<std::mutex> lock(guard);
    auto it = table.find(key(handle));
    if (it == table.end()) return {};
    auto entry = it->second;
    if (remove) table.erase(it);
    return entry;
}
template<class T>
T *linkInfo(const void *next, VkStructureType tag) {
    while (next) {
        auto *node = static_cast<const VkBaseInStructure *>(next);
        if (node->sType == tag) {
            auto *link = static_cast<const T *>(next);
            if (link->function == VK_LAYER_LINK_INFO) return const_cast<T *>(link);
        }
        next = node->pNext;
    }
    return nullptr;
}

VKAPI_ATTR VkResult VKAPI_CALL createInstance(const VkInstanceCreateInfo *info,
    const VkAllocationCallbacks *alloc, VkInstance *out) {
    auto *link = linkInfo<VkLayerInstanceCreateInfo>(info->pNext, VK_STRUCTURE_TYPE_LOADER_INSTANCE_CREATE_INFO);
    if (!link || !link->u.pLayerInfo) return VK_ERROR_INITIALIZATION_FAILED;
    const auto next = *link->u.pLayerInfo;
    link->u.pLayerInfo = next.pNext;
    auto get = next.pfnNextGetInstanceProcAddr;
    auto create = reinterpret_cast<PFN_vkCreateInstance>(get(nullptr, "vkCreateInstance"));
    if (!create) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult status = create(info, alloc, out);
    if (status != VK_SUCCESS) return status;
    auto destroy = reinterpret_cast<PFN_vkDestroyInstance>(get(*out, "vkDestroyInstance"));
    try {
        std::lock_guard<std::mutex> lock(guard);
        instances[key(*out)] = {*out, get, next.pfnNextGetPhysicalDeviceProcAddr, destroy};
    } catch (...) {
        destroy(*out, alloc);
        return VK_ERROR_OUT_OF_HOST_MEMORY;
    }
    return status;
}

VKAPI_ATTR void VKAPI_CALL destroyInstance(VkInstance h, const VkAllocationCallbacks *alloc) {
    if (!h) return;
    auto parent = lookup(instances, h, true);
    if (parent.destroy) parent.destroy(h, alloc);
}

VKAPI_ATTR VkResult VKAPI_CALL createDevice(VkPhysicalDevice physical,
    const VkDeviceCreateInfo *info, const VkAllocationCallbacks *alloc, VkDevice *out) {
    auto *link = linkInfo<VkLayerDeviceCreateInfo>(info->pNext, VK_STRUCTURE_TYPE_LOADER_DEVICE_CREATE_INFO);
    auto parent = lookup(instances, physical);
    if (!parent.handle || !link || !link->u.pLayerInfo) return VK_ERROR_INITIALIZATION_FAILED;
    const auto next = *link->u.pLayerInfo;
    link->u.pLayerInfo = next.pNext;
    auto create = reinterpret_cast<PFN_vkCreateDevice>(next.pfnNextGetInstanceProcAddr(parent.handle, "vkCreateDevice"));
    if (!create) return VK_ERROR_INITIALIZATION_FAILED;
    VkResult status = create(physical, info, alloc, out);
    if (status != VK_SUCCESS) return status;
    auto get = next.pfnNextGetDeviceProcAddr;
    auto destroy = reinterpret_cast<PFN_vkDestroyDevice>(get(*out, "vkDestroyDevice"));
    auto present = reinterpret_cast<PFN_vkQueuePresentKHR>(get(*out, "vkQueuePresentKHR"));
    try {
        std::lock_guard<std::mutex> lock(guard);
        devices[key(*out)] = {get, destroy, present};
    } catch (...) {
        destroy(*out, alloc);
        return VK_ERROR_OUT_OF_HOST_MEMORY;
    }
    return status;
}

VKAPI_ATTR void VKAPI_CALL destroyDevice(VkDevice h, const VkAllocationCallbacks *alloc) {
    if (!h) return;
    auto parent = lookup(devices, h, true);
    if (parent.destroy) parent.destroy(h, alloc);
}

VKAPI_ATTR VkResult VKAPI_CALL present(VkQueue queue, const VkPresentInfoKHR *info) {
    auto parent = lookup(devices, queue);
    if (!parent.present) return VK_ERROR_EXTENSION_NOT_PRESENT;
    static Trace trace;
    LARGE_INTEGER start, end;
    QueryPerformanceCounter(&start);
    VkResult status = parent.present(queue, info);
    QueryPerformanceCounter(&end);
    trace.push({start.QuadPart, end.QuadPart, status, 0},
               info->swapchainCount == 1 ? info->pSwapchains[0] : VK_NULL_HANDLE);
    return status;
}

VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL deviceProc(VkDevice h, const char *name) {
    if (!strcmp(name, "vkGetDeviceProcAddr")) return reinterpret_cast<PFN_vkVoidFunction>(deviceProc);
    if (!h) return nullptr;
    auto parent = lookup(devices, h);
    if (!parent.get) return nullptr;
    if (!strcmp(name, "vkDestroyDevice")) return reinterpret_cast<PFN_vkVoidFunction>(destroyDevice);
    if (!strcmp(name, "vkQueuePresentKHR") && parent.present) return reinterpret_cast<PFN_vkVoidFunction>(present);
    return parent.get(h, name);
}

VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL instanceProc(VkInstance h, const char *name) {
    if (!strcmp(name, "vkGetInstanceProcAddr")) return reinterpret_cast<PFN_vkVoidFunction>(instanceProc);
    if (!strcmp(name, "vkCreateInstance")) return reinterpret_cast<PFN_vkVoidFunction>(createInstance);
    if (!h) return nullptr;
    auto parent = lookup(instances, h);
    if (!parent.get) return nullptr;
    if (!strcmp(name, "vkDestroyInstance")) return reinterpret_cast<PFN_vkVoidFunction>(destroyInstance);
    if (!strcmp(name, "vkGetDeviceProcAddr")) return reinterpret_cast<PFN_vkVoidFunction>(deviceProc);
    if (!strcmp(name, "vkCreateDevice")) return reinterpret_cast<PFN_vkVoidFunction>(createDevice);
    if (!strcmp(name, "vkDestroyDevice")) return reinterpret_cast<PFN_vkVoidFunction>(destroyDevice);
    auto fn = parent.get(h, name);
    if (fn && !strcmp(name, "vkQueuePresentKHR")) return reinterpret_cast<PFN_vkVoidFunction>(present);
    return fn;
}

VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL physicalProc(VkInstance h, const char *name) {
    if (!h) return nullptr;
    auto parent = lookup(instances, h);
    return parent.physical ? parent.physical(h, name) : nullptr;
}
}

#pragma comment(linker, "/export:vkNegotiateLoaderLayerInterfaceVersion")
extern "C" VKAPI_ATTR VkResult VKAPI_CALL
vkNegotiateLoaderLayerInterfaceVersion(VkNegotiateLayerInterface *info) {
    if (!info || info->loaderLayerInterfaceVersion < 2) return VK_ERROR_INITIALIZATION_FAILED;
    info->loaderLayerInterfaceVersion = 2;
    info->pfnGetInstanceProcAddr = instanceProc;
    info->pfnGetDeviceProcAddr = deviceProc;
    info->pfnGetPhysicalDeviceProcAddr = physicalProc;
    return VK_SUCCESS;
}
