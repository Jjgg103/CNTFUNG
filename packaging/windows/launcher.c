/* Lanzador de CNTFUNG para Windows 10/11.
 * Ejecuta  runtime\pythonw.exe -I -m <MODULO> [argumentos]  desde la carpeta del .exe
 * y fija CNTFUNG_HOME a esa carpeta (allí están engenie.exe, data\ y docs\).
 * Autor: Juan José García Gil. Desarrollado con la asistencia de Claude (Anthropic).
 * Se compila dos veces: -DMODULO=L"cntfung" (CNTFUNG.exe) y -DMODULO=L"cntfung.circuitsim" (Simulador.exe). */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <wchar.h>

#ifndef MODULO
#define MODULO L"cntfung"
#endif
#ifndef TITULO
#define TITULO L"CNTFUNG"
#endif

static void fallo(const wchar_t *msg) { MessageBoxW(NULL, msg, TITULO, MB_ICONERROR | MB_OK); }

int WINAPI wWinMain(HINSTANCE h, HINSTANCE p, PWSTR args, int show) {
    (void)h; (void)p; (void)show;
    wchar_t dir[MAX_PATH], py[MAX_PATH + 32];
    DWORD n = GetModuleFileNameW(NULL, dir, MAX_PATH);
    if (n == 0 || n >= MAX_PATH) { fallo(L"No se pudo determinar la carpeta del programa."); return 1; }
    wchar_t *barra = wcsrchr(dir, L'\\');
    if (barra) *barra = L'\0';

    swprintf(py, MAX_PATH + 32, L"%ls\\runtime\\pythonw.exe", dir);
    if (GetFileAttributesW(py) == INVALID_FILE_ATTRIBUTES) {
        fallo(L"Falta la carpeta «runtime» junto al programa.\n"
              L"Descomprima el .zip completo y no mueva los archivos por separado.");
        return 1;
    }
    SetEnvironmentVariableW(L"CNTFUNG_HOME", dir);

    size_t len = wcslen(py) + wcslen(MODULO) + (args ? wcslen(args) : 0) + 32;
    wchar_t *cmd = HeapAlloc(GetProcessHeap(), 0, len * sizeof(wchar_t));
    if (!cmd) return 1;
    swprintf(cmd, len, L"\"%ls\" -I -m %ls %ls", py, MODULO, args ? args : L"");

    STARTUPINFOW si = { .cb = sizeof si };
    PROCESS_INFORMATION pi;
    if (!CreateProcessW(py, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        fallo(L"No se pudo iniciar el intérprete de Python incluido (runtime\\pythonw.exe).");
        return 1;
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD rc = 0;
    GetExitCodeProcess(pi.hProcess, &rc);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return (int)rc;
}
