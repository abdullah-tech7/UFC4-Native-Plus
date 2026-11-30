#define _WIN32_WINNT 0x0601
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winsock2.h>
#include <ws2tcpip.h>
#include <wchar.h>
#include <shlobj.h>

#define ID_OFFLINE 1001
#define ID_HOST 1002
#define ID_JOIN 1003
#define ID_ADDRESS 1004
#define ID_START 1005
#define ID_PLAYER 1006
#define ID_GAME 1007
#define ID_BROWSE 1008

static wchar_t root_dir[32768];
static HWND address_edit, player_edit, game_edit;
static HFONT ui_font;

static void make_label(HWND parent, const wchar_t *text, int x, int y, int width, int height) {
    HWND control = CreateWindowW(L"STATIC", text, WS_VISIBLE | WS_CHILD,
                                 x, y, width, height, parent, NULL, NULL, NULL);
    SendMessageW(control, WM_SETFONT, (WPARAM)ui_font, TRUE);
}

static void default_address(wchar_t *out, size_t size) {
    WSADATA data;
    SOCKET sock = INVALID_SOCKET;
    struct sockaddr_in target = {0}, local = {0};
    int length = sizeof local;
    lstrcpynW(out, L"127.0.0.1", (int)size);
    if (WSAStartup(MAKEWORD(2, 2), &data) != 0) return;
    sock = socket(AF_INET, SOCK_DGRAM, 0);
    if (sock == INVALID_SOCKET) { WSACleanup(); return; }
    target.sin_family = AF_INET;
    target.sin_port = htons(9);
    InetPtonW(AF_INET, L"192.0.2.1", &target.sin_addr);
    if (connect(sock, (const struct sockaddr *)&target, sizeof target) == 0 &&
        getsockname(sock, (struct sockaddr *)&local, &length) == 0) {
        if (InetNtopW(AF_INET, &local.sin_addr, out, (DWORD)size) == NULL)
            lstrcpynW(out, L"127.0.0.1", (int)size);
    }
    closesocket(sock);
    WSACleanup();
}

static void choose_game(HWND window) {
    wchar_t path[32768] = {0}, display[MAX_PATH] = {0};
    BROWSEINFOW info = {0};
    HRESULT initialized = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
    info.hwndOwner = window;
    info.pszDisplayName = display;
    info.lpszTitle = L"Выберите распакованную папку EA SPORTS UFC 4";
    info.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE;
    LPITEMIDLIST item = SHBrowseForFolderW(&info);
    if (item != NULL) {
        if (SHGetPathFromIDListW(item, path)) SetWindowTextW(game_edit, path);
        CoTaskMemFree(item);
    }
    if (SUCCEEDED(initialized)) CoUninitialize();
}

/* Quote one argument the way CommandLineToArgvW undoes it. */
static int append_argument(wchar_t *line, size_t size, const wchar_t *argument) {
    size_t at = wcslen(line), backslashes = 0;
    if (at >= size) return 0;
    if (at) line[at++] = L' ';
    if (at + 1 >= size) return 0;
    line[at++] = L'"';
    for (const wchar_t *p = argument; *p; ++p) {
        if (*p == L'\\') {
            if (at + 1 >= size) return 0;
            ++backslashes;
            line[at++] = *p;
            continue;
        }
        size_t copies = *p == L'"' ? backslashes * 2 + 1 : backslashes;
        if (at + copies + 1 >= size) return 0;
        for (size_t i = 0; i < copies; ++i) line[at++] = L'\\';
        backslashes = 0;
        line[at++] = *p;
    }
    if (at + backslashes * 2 + 2 >= size) return 0;
    for (size_t i = 0; i < backslashes * 2; ++i) line[at++] = L'\\';
    line[at++] = L'"';
    line[at] = 0;
    return 1;
}

static void start_game(HWND window) {
    wchar_t game[32768] = {0};
    GetWindowTextW(game_edit, game, 32768);
    if (!game[0]) {
        MessageBoxW(window, L"Выберите распакованную папку EA SPORTS UFC 4.",
                    L"UFC 4 — запуск", MB_OK | MB_ICONWARNING);
        SetFocus(game_edit);
        return;
    }
    int mode = ID_OFFLINE;
    if (IsDlgButtonChecked(window, ID_HOST)) mode = ID_HOST;
    if (IsDlgButtonChecked(window, ID_JOIN)) mode = ID_JOIN;
    wchar_t address[256] = {0};
    if (mode != ID_OFFLINE) {
        GetWindowTextW(address_edit, address, 256);
        if (!address[0]) {
            MessageBoxW(window, L"Введите IPv4-адрес хоста в локальной сети или VPN.",
                        L"UFC 4 — онлайн", MB_OK | MB_ICONWARNING);
            SetFocus(address_edit);
            return;
        }
    }
    wchar_t player[256] = {0}, command[32768];
    if (mode != ID_OFFLINE) GetWindowTextW(player_edit, player, 256);
    if (swprintf(command, 32768, L"\"%ls\\UFC4.exe\"", root_dir) < 0 ||
        !append_argument(command, 32768, L"--game") ||
        !append_argument(command, 32768, game) ||
        (mode != ID_OFFLINE &&
         (!append_argument(command, 32768, L"--online-mode") ||
          !append_argument(command, 32768, mode == ID_HOST ? L"host" : L"join") ||
          !append_argument(command, 32768, L"--online-server") ||
          !append_argument(command, 32768, address) ||
          (player[0] && (!append_argument(command, 32768, L"--player-name") ||
                         !append_argument(command, 32768, player)))))) {
        MessageBoxW(window, L"Не удалось сформировать команду запуска.", L"UFC 4 — онлайн",
                    MB_OK | MB_ICONERROR);
        return;
    }
    STARTUPINFOW startup = {.cb = sizeof startup};
    PROCESS_INFORMATION process = {0};
    if (!CreateProcessW(NULL, command, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL,
                        root_dir, &startup, &process)) {
        MessageBoxW(window, L"Не удалось запустить UFC4.exe.", L"UFC 4 — онлайн",
                    MB_OK | MB_ICONERROR);
        return;
    }
    CloseHandle(process.hThread);
    CloseHandle(process.hProcess);
    DestroyWindow(window);
}

static LRESULT CALLBACK window_proc(HWND window, UINT message, WPARAM wparam, LPARAM lparam) {
    (void)lparam;
    switch (message) {
    case WM_CREATE:
        make_label(window, L"UFC 4 — запуск и приватный онлайн", 24, 18, 520, 28);
        make_label(window, L"Папка игры:", 24, 60, 140, 22);
        game_edit = CreateWindowW(L"EDIT", NULL, WS_VISIBLE | WS_CHILD | WS_BORDER,
                                  24, 84, 430, 28, window, (HMENU)(INT_PTR)ID_GAME,
                                  NULL, NULL);
        SendMessageW(game_edit, EM_SETCUEBANNER, TRUE,
                     (LPARAM)L"Папка с распакованным eboot.bin");
        CreateWindowW(L"BUTTON", L"Обзор…", WS_VISIBLE | WS_CHILD | BS_PUSHBUTTON,
                      470, 84, 100, 28, window, (HMENU)(INT_PTR)ID_BROWSE, NULL, NULL);
        CreateWindowW(L"BUTTON", L"Офлайн", WS_VISIBLE | WS_CHILD | BS_AUTORADIOBUTTON,
                      24, 134, 120, 28, window, (HMENU)(INT_PTR)ID_OFFLINE, NULL, NULL);
        CreateWindowW(L"BUTTON", L"Хост", WS_VISIBLE | WS_CHILD | BS_AUTORADIOBUTTON,
                      154, 134, 120, 28, window, (HMENU)(INT_PTR)ID_HOST, NULL, NULL);
        CreateWindowW(L"BUTTON", L"Подключиться", WS_VISIBLE | WS_CHILD | BS_AUTORADIOBUTTON,
                      284, 134, 170, 28, window, (HMENU)(INT_PTR)ID_JOIN, NULL, NULL);
        CheckDlgButton(window, ID_OFFLINE, BST_CHECKED);
        make_label(window, L"Имя игрока (пусто = сохранённое):", 24, 184, 220, 22);
        player_edit = CreateWindowW(L"EDIT", NULL, WS_VISIBLE | WS_CHILD | WS_BORDER,
                                    244, 180, 280, 28, window, (HMENU)(INT_PTR)ID_PLAYER,
                                    NULL, NULL);
        SendMessageW(player_edit, EM_SETCUEBANNER, TRUE, (LPARAM)L"Player 1 / UFC4-xxxxxxxx");
        make_label(window, L"IPv4 хоста (LAN/VPN):", 24, 226, 220, 22);
        address_edit = CreateWindowW(L"EDIT", NULL, WS_VISIBLE | WS_CHILD | WS_BORDER,
                                      244, 222, 280, 28, window, (HMENU)(INT_PTR)ID_ADDRESS,
                                      NULL, NULL);
        make_label(window, L"Хост сообщает этот адрес другу. Откройте нужные порты в фаерволе.",
                   24, 268, 540, 42);
        CreateWindowW(L"BUTTON", L"Запустить", WS_VISIBLE | WS_CHILD | BS_DEFPUSHBUTTON,
                      400, 352, 170, 36, window, (HMENU)(INT_PTR)ID_START, NULL, NULL);
        make_label(window, L"UFC4.exe запускает офлайн. Этот интерфейс добавляет приватный онлайн.",
                   24, 356, 350, 44);
        return 0;
    case WM_COMMAND:
        if (LOWORD(wparam) == ID_BROWSE && HIWORD(wparam) == BN_CLICKED) {
            choose_game(window);
            return 0;
        }
        if (LOWORD(wparam) == ID_START && HIWORD(wparam) == BN_CLICKED) {
            start_game(window);
            return 0;
        }
        break;
    case WM_DESTROY:
        PostQuitMessage(0);
        return 0;
    }
    return DefWindowProcW(window, message, wparam, lparam);
}

int WINAPI wWinMain(HINSTANCE instance, HINSTANCE previous, LPWSTR args, int show) {
    (void)previous; (void)args; (void)show;
    DWORD count = GetModuleFileNameW(NULL, root_dir, 32768);
    if (!count || count >= 32768) return 2;
    wchar_t *slash = wcsrchr(root_dir, L'\\');
    if (!slash) return 2;
    *slash = 0;
    ui_font = CreateFontW(-15, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE,
                          DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS,
                          CLEARTYPE_QUALITY, DEFAULT_PITCH | FF_DONTCARE, L"Segoe UI");
    WNDCLASSW cls = {0};
    cls.lpfnWndProc = window_proc;
    cls.hInstance = instance;
    cls.hCursor = LoadCursor(NULL, IDC_ARROW);
    cls.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);
    cls.lpszClassName = L"UFC4OnlineWindow";
    RegisterClassW(&cls);
    HWND window = CreateWindowW(cls.lpszClassName, L"UFC 4 — Private Online",
                                WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX,
                                CW_USEDEFAULT, CW_USEDEFAULT, 600, 430, NULL, NULL, instance, NULL);
    if (!window) return 3;
    wchar_t address[256];
    default_address(address, 256);
    SetWindowTextW(address_edit, address);
    HDC dc = GetDC(window);
    HGDIOBJ old = SelectObject(dc, ui_font);
    SendMessageW(window, WM_SETFONT, (WPARAM)ui_font, TRUE);
    SelectObject(dc, old);
    ReleaseDC(window, dc);
    ShowWindow(window, SW_SHOW);
    UpdateWindow(window);
    MSG message;
    while (GetMessageW(&message, NULL, 0, 0) > 0) {
        if (!IsDialogMessageW(window, &message)) {
            TranslateMessage(&message);
            DispatchMessageW(&message);
        }
    }
    DeleteObject(ui_font);
    return (int)message.wParam;
}
