"""Report bodies and log snippets for tests.

The log lines are written by hand in the format Wine, DXVK and MoltenVK
print for each failure. They are not captured from real launches.
"""

import uuid

LOGS = {
    "dxvk_device": "info:  DXVK: v2.6.2\nerr:   DxvkInstance: Failed to create device\n",
    "vulkan_missing": "err:vulkan:wine_vk_init Failed to load vulkan library libMoltenVK.dylib\n",
    "missing_dll": "err:module:import_dll Library VCRUNTIME140_1.dll (which is needed by "
                   "L\"C:\\\\Games\\\\x.exe\") not found\n",
    "page_fault": "wine: Unhandled page fault on read access to 0000000000000018 at address 0000000140123456\n",
    "anti_cheat": "EasyAntiCheat: Failed to initialize\nwine: Unhandled page fault on read access\n",
    "bad_exe_format": "wine: Bad EXE format for C:\\Games\\x.exe.\n",
    "rosetta_missing": "zsh: Bad CPU type in executable: wine64\n",
    "fd_limit": "esync: up to 4096 objects\nerr:esync: Too many open files\n",
    "dotnet_missing": "err:mscoree:CLRMetaHost_GetRuntime Wine Mono is not installed\n",
    "d3d_feature_level": "err:d3d:D3D11CreateDevice Unsupported feature level 12_0\n",
    "out_of_memory": "err:virtual:allocate_virtual_memory out of memory for allocation\n",
    "unknown": "fixme:ntdll:NtQuerySystemInformation info_class 0x99\n",
}


def report(**changes):
    body = {
        "schema": 1,
        "report_id": str(uuid.uuid4()),
        "install_id": "0b6f5f1e-6a5b-4c1e-9d0a-1f2e3d4c5b6a",
        "game_id": "skyrim-se",
        "chip": "apple-m2",
        "macos": "15",
        "wine": "9.0",
        "dxvk_version": "2.6.2",
        "config": {"windows_version": "win10", "arch": "win64", "dxvk": True,
                   "dll_overrides": {}, "env": {"DXVK_ASYNC": "1"}},
        "outcome": "success",
        "exit_code": 0,
        "duration_s": 1800,
        "log_tail": "",
    }
    body.update(changes)
    return body
