#define UNICODE
#define _UNICODE
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>
static int framework_ready(void) {
    HKEY key; DWORD release = 0, size = sizeof(release), type = 0;
    if (RegOpenKeyExW(HKEY_LOCAL_MACHINE, L"SOFTWARE\\Microsoft\\NET Framework Setup\\NDP\\v4\\Full", 0, KEY_QUERY_VALUE | KEY_WOW64_32KEY, &key) != ERROR_SUCCESS) return 0;
    LONG result = RegQueryValueExW(key, L"Release", NULL, &type, (BYTE*)&release, &size);
    RegCloseKey(key);
    return result == ERROR_SUCCESS && type == REG_DWORD && release >= 528040;
}
int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, PWSTR command, int show) {
    wchar_t directory[MAX_PATH], program[MAX_PATH], script[MAX_PATH], parameters[MAX_PATH + 120];
    (void)instance; (void)previous; (void)command; (void)show;
    if (!GetModuleFileNameW(NULL, directory, MAX_PATH)) return 1;
    wchar_t *last = wcsrchr(directory, L'\\'); if (!last) return 1; *last = 0;
    if (!framework_ready()) {
        if (MessageBoxW(NULL, L"此电脑需要安装 Microsoft .NET Framework 4.8。是否从微软下载安装？安装可能需要管理员权限和重新启动。", L"键鼠跨屏", MB_YESNO | MB_ICONINFORMATION) != IDYES) return 1;
        if (swprintf(script, MAX_PATH, L"%ls\\install-runtime.ps1", directory) < 0 || swprintf(parameters, MAX_PATH + 120, L"-NoProfile -ExecutionPolicy Bypass -File \"%ls\"", script) < 0) return 1;
        SHELLEXECUTEINFOW info = { sizeof(info) };
        info.fMask = SEE_MASK_NOCLOSEPROCESS; info.lpFile = L"powershell.exe"; info.lpParameters = parameters; info.nShow = SW_HIDE;
        if (!ShellExecuteExW(&info) || !info.hProcess) { MessageBoxW(NULL, L"无法启动运行库下载程序。", L"键鼠跨屏", MB_OK | MB_ICONERROR); return 1; }
        WaitForSingleObject(info.hProcess, INFINITE);
        DWORD exitCode = 1; GetExitCodeProcess(info.hProcess, &exitCode); CloseHandle(info.hProcess);
        if (exitCode != 0 || !framework_ready()) return 1;
    }
    if (swprintf(program, MAX_PATH, L"%ls\\app\\wotty-Cursor-Leap.exe", directory) < 0) return 1;
    if ((INT_PTR)ShellExecuteW(NULL, L"open", program, NULL, directory, SW_SHOWNORMAL) <= 32) {
        MessageBoxW(NULL, L"无法启动程序，请确认已完整解压所有文件。", L"键鼠跨屏", MB_OK | MB_ICONERROR); return 1;
    }
    return 0;
}
