/*
 * system_info.exe: runs *inside* a Wine prefix and reports what a Windows
 * program sees there. Useful for checking that a preset's Windows version
 * and architecture took effect, and for telling Wine apart from real
 * Windows when debugging.
 *
 *   wine64 system_info.exe            one JSON object on stdout
 *   wine64 system_info.exe --pause    wait for Enter (when double-clicked)
 *
 * Cross-compile: x86_64-w64-mingw32-gcc -O2 -o system_info.exe system_info.c
 */

#include <windows.h>
#include <stdio.h>
#include <string.h>

typedef LONG(WINAPI *RtlGetVersion_t)(PRTL_OSVERSIONINFOW);
typedef const char *(CDECL *wine_get_version_t)(void);
typedef BOOL(WINAPI *IsWow64Process2_t)(HANDLE, USHORT *, USHORT *);

static const char *arch_name(WORD a) {
    switch (a) {
        case PROCESSOR_ARCHITECTURE_AMD64: return "AMD64";
        case PROCESSOR_ARCHITECTURE_ARM64: return "ARM64";
        case PROCESSOR_ARCHITECTURE_INTEL: return "x86";
        default: return "unknown";
    }
}

int main(int argc, char **argv) {
    SYSTEM_INFO native, current;
    GetNativeSystemInfo(&native);   /* the machine Wine reports */
    GetSystemInfo(&current);        /* what this process sees (differs under WoW64) */

    /* GetVersionEx lies to un-manifested programs; RtlGetVersion doesn't,
     * so this shows the version winecfg actually set. */
    RTL_OSVERSIONINFOW ver = {sizeof ver};
    HMODULE ntdll = GetModuleHandleA("ntdll.dll");
    RtlGetVersion_t RtlGetVersion = (RtlGetVersion_t)GetProcAddress(ntdll, "RtlGetVersion");
    if (RtlGetVersion) RtlGetVersion(&ver);

    /* Wine exports wine_get_version from ntdll; Windows does not. */
    wine_get_version_t wine_get_version =
        (wine_get_version_t)GetProcAddress(ntdll, "wine_get_version");

    BOOL wow64 = FALSE;
    IsWow64Process(GetCurrentProcess(), &wow64);

    MEMORYSTATUSEX mem = {sizeof mem};
    GlobalMemoryStatusEx(&mem);

    /* Which d3d11.dll got loaded? Wine's own builtin DLLs carry the marker
     * "Wine builtin DLL" right after the DOS header (offset 0x40); DXVK's
     * don't. So a loaded d3d11 without the marker means the override works. */
    char d3d11_path[MAX_PATH] = "";
    int d3d11_builtin = -1;
    HMODULE d3d11 = LoadLibraryA("d3d11.dll");
    if (d3d11 && GetModuleFileNameA(d3d11, d3d11_path, MAX_PATH)) {
        FILE *f = fopen(d3d11_path, "rb");
        char stub[32] = {0};
        if (f) {
            if (fseek(f, 0x40, SEEK_SET) == 0 && fread(stub, 1, 16, f) == 16)
                d3d11_builtin = memcmp(stub, "Wine builtin DLL", 16) == 0 ||
                                memcmp(stub, "Wine placeholder", 16) == 0;
            fclose(f);
        }
    }
    for (char *c = d3d11_path; *c; c++) if (*c == '\\') *c = '/';

    printf("{\"native_arch\":\"%s\",\"process_arch\":\"%s\",\"wow64\":%s,",
           arch_name(native.wProcessorArchitecture),
           arch_name(current.wProcessorArchitecture), wow64 ? "true" : "false");
    printf("\"processors\":%lu,\"processor_level\":%u,\"processor_revision\":%u,",
           (unsigned long)native.dwNumberOfProcessors, native.wProcessorLevel,
           native.wProcessorRevision);
    printf("\"windows_version\":\"%lu.%lu.%lu\",",
           ver.dwMajorVersion, ver.dwMinorVersion, ver.dwBuildNumber);
    printf("\"memory_mb\":%llu,", (unsigned long long)(mem.ullTotalPhys / (1024 * 1024)));
    printf("\"wine\":%s%s%s,", wine_get_version ? "\"" : "",
           wine_get_version ? wine_get_version() : "null", wine_get_version ? "\"" : "");
    printf("\"d3d11_path\":\"%s\",\"d3d11_is_wine_builtin\":%s}\n", d3d11_path,
           d3d11_builtin < 0 ? "null" : d3d11_builtin ? "true" : "false");

    if (argc > 1 && strcmp(argv[1], "--pause") == 0) {
        printf("Press Enter to close...");
        getchar();
    }
    return 0;
}
