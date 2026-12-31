' =============================================================================
' ESSENTIAL PROCESS:
' VBA standard module providing Excel / Office integration for universal-logger,
' exposing Declare statements for UniLog C ABI v2 and full embedded DistConf
' C ABI v1, caller-owned config reads (UniLog_Config_GetInto), explicit
' flush/write status, and clean message pump teardown.
'
' DATA FLOW:
' 1. Input: VBA string messages, log levels, and procedure caller metadata.
' 2. Logic: Marshalling VBA strings to C-style null-terminated byte arrays and invoking libunilog.dll.
' 3. Output: Dispatches logs from Excel/Access macros to the central telemetry daemon.
'
' KEY PARAMETERS:
' - app_name: Identifier for the Excel workbook or VBA project.
' =============================================================================

Attribute VB_Name = "UniLog"
' -----------------------------------------------------------------------------------------------
' UniLog - VBA Bridge for Microsoft Excel
' -----------------------------------------------------------------------------------------------
' This module allows calling the Universal Logger (Go) shared library from VBA.
' Ensure that libunilog.dll is in the same directory as the workbook or in a
' directory listed in the system PATH.
' -----------------------------------------------------------------------------------------------

Option Explicit

#If VBA7 Then
    Private Type POINTAPI
        x As Long
        y As Long
    End Type

    Private Type WIN_MSG
        hwnd As LongPtr
        message As Long
        wParam As LongPtr
        lParam As LongPtr
        time As Long
        pt As POINTAPI
    End Type

    ' 64-bit Excel — UniLog C ABI v2
    Private Declare PtrSafe Function UniLog_GetABIVersion Lib "libunilog.dll" () As Long
    Private Declare PtrSafe Function UniLog_Init Lib "libunilog.dll" (ByVal appName As String, ByVal configProfile As String, ByVal loggerProfile As String, ByVal logLevel As Long, ByVal useLocalNotifier As Long, ByVal configHandle As LongPtr) As LongPtr
    Private Declare PtrSafe Sub UniLog_Close Lib "libunilog.dll" (ByVal handle As LongPtr)
    Private Declare PtrSafe Sub UniLog_FreeString Lib "libunilog.dll" (ByVal ptr As LongPtr)
    Private Declare PtrSafe Function UniLog_Config_Get Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal section As String, ByVal key As String) As LongPtr
    Private Declare PtrSafe Function UniLog_Config_GetInto Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal section As String, ByVal key As String, ByVal outBuf As String, ByVal capacity As LongPtr, ByRef required As LongPtr) As Long
    Private Declare PtrSafe Sub UniLog_Config_Set Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal section As String, ByVal key As String, ByVal value As String)
    Private Declare PtrSafe Function UniLog_Config_SetEx Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal section As String, ByVal key As String, ByVal value As String) As Long
    Private Declare PtrSafe Sub UniLog_LogWithMetadata Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal level As LongLong, ByVal msg As String, ByVal file As String, ByVal line As String, ByVal functionName As String, ByVal moduleName As String)
    Private Declare PtrSafe Function UniLog_GetLevelPtr Lib "libunilog.dll" (ByVal handle As LongPtr) As LongPtr
    Private Declare PtrSafe Sub UniLog_SetLevel Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal level As LongLong)
    Private Declare PtrSafe Function UniLog_GetLevel Lib "libunilog.dll" (ByVal handle As LongPtr) As LongLong
    Private Declare PtrSafe Sub UniLog_AddMetadata Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal key As String, ByVal value As String)
    Private Declare PtrSafe Sub UniLog_SetMetadata Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal jsonMetadata As String)
    Private Declare PtrSafe Sub UniLog_Flush Lib "libunilog.dll" (ByVal handle As LongPtr)
    Private Declare PtrSafe Function UniLog_FlushEx Lib "libunilog.dll" (ByVal handle As LongPtr) As Long

    ' EMBEDDED DISTCONF C ABI v1 COMPATIBILITY LAYER (Microservice Toolbox Support)
    Private Declare PtrSafe Function DistConf_GetABIVersion Lib "libunilog.dll" () As Long
    Private Declare PtrSafe Sub DistConf_FreeString Lib "libunilog.dll" (ByVal ptr As LongPtr)
    Private Declare PtrSafe Function DistConf_New Lib "libunilog.dll" (ByVal profile As String) As LongPtr
    Private Declare PtrSafe Sub DistConf_Close Lib "libunilog.dll" (ByVal handle As LongPtr)
    Private Declare PtrSafe Function DistConf_Get Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal section As String, ByVal key As String) As LongPtr
    Private Declare PtrSafe Function DistConf_Set Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal section As String, ByVal key As String, ByVal value As String) As LongLong
    Private Declare PtrSafe Function DistConf_Sync Lib "libunilog.dll" (ByVal handle As LongPtr) As LongLong
    Private Declare PtrSafe Function DistConf_GetAddress Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal capability As String) As LongPtr
    Private Declare PtrSafe Function DistConf_GetGRPCAddress Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal capability As String) As LongPtr
    Private Declare PtrSafe Function DistConf_GetRESTAddress Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal capability As String) As LongPtr
    Private Declare PtrSafe Function DistConf_GetCapability Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal capability As String) As LongPtr
    Private Declare PtrSafe Function DistConf_GetFullConfig Lib "libunilog.dll" (ByVal handle As LongPtr) As LongPtr
    Private Declare PtrSafe Function DistConf_GetLastError Lib "libunilog.dll" () As LongPtr
    Private Declare PtrSafe Function DistConf_GetLastErrorCode Lib "libunilog.dll" () As LongLong
    Private Declare PtrSafe Function DistConf_Decrypt Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal ciphertext As String) As LongPtr
    Private Declare PtrSafe Function DistConf_IsValid Lib "libunilog.dll" (ByVal handle As LongPtr) As LongLong
    Private Declare PtrSafe Function DistConf_ApplyFileOverride Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal filename As String) As LongPtr
    Private Declare PtrSafe Function DistConf_ValidateMandatoryServices Lib "libunilog.dll" (ByVal handle As LongPtr) As LongLong
    Private Declare PtrSafe Function DistConf_ShareConfig Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal jsonData As String) As LongLong
    Private Declare PtrSafe Sub DistConf_OnLiveConfUpdate Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal callback As LongPtr)
    Private Declare PtrSafe Sub DistConf_OnRegistryUpdate Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal callback As LongPtr)

    ' --- VBA CALLBACK BRIDGE ---
    Private Declare PtrSafe Sub UniLog_OnConfigUpdate Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal callback As LongPtr)
    Private Declare PtrSafe Function UniLog_OnConfigUpdateEx Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal callback As LongPtr) As Long
    Private Declare PtrSafe Sub UniLog_RegisterVBAWindow Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal hwnd As LongPtr, ByVal msgId As Long)
    Private Declare PtrSafe Sub UniLog_RegisterNotifCallback Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal callback As LongPtr)
    Private Declare PtrSafe Function UniLog_RegisterNotifCallbackEx Lib "libunilog.dll" (ByVal handle As LongPtr, ByVal callback As LongPtr) As Long

    ' Windows API for Message Pump
    Private Declare PtrSafe Function CreateWindowExA Lib "user32" (ByVal dwExStyle As Long, ByVal lpClassName As String, ByVal lpWindowName As String, ByVal dwStyle As Long, ByVal x As Long, ByVal y As Long, ByVal nWidth As Long, ByVal nHeight As Long, ByVal hWndParent As LongPtr, ByVal hMenu As LongPtr, ByVal hInstance As LongPtr, lpParam As Any) As LongPtr
    Private Declare PtrSafe Function DestroyWindow Lib "user32" (ByVal hwnd As LongPtr) As Long
    Private Declare PtrSafe Function SetWindowLongPtrA Lib "user32" Alias "SetWindowLongPtrA" (ByVal hwnd As LongPtr, ByVal nIndex As Long, ByVal dwNewLong As LongPtr) As LongPtr
    Private Declare PtrSafe Function CallWindowProcA Lib "user32" (ByVal lpPrevWndFunc As LongPtr, ByVal hwnd As LongPtr, ByVal msg As Long, ByVal wParam As LongPtr, ByVal lParam As LongPtr) As LongPtr
    Private Declare PtrSafe Function PeekMessageA Lib "user32" (ByRef lpMsg As WIN_MSG, ByVal hwnd As LongPtr, ByVal wMsgFilterMin As Long, ByVal wMsgFilterMax As Long, ByVal wRemoveMsg As Long) As Long
    Private Declare PtrSafe Function GetModuleHandleA Lib "kernel32" (ByVal lpModuleName As String) As LongPtr

    ' Constants
    Private Const GWLP_WNDPROC As Long = -4
    Private Const WM_USER As Long = &H400
    Private Const HWND_MESSAGE As Long = -3
    Private Const PM_REMOVE As Long = &H1

    ' Status codes matching libunilog.h
    Private Const UNILOG_ABI_VERSION As Long = 2
    Private Const DISTCONF_ABI_VERSION As Long = 1
    Private Const UNILOG_OK As Long = 0
    Private Const UNILOG_ERR_BUFFER_TOO_SMALL As Long = 5

    ' User-definable Message ID for the callback
    Private Const UNILOG_UPDATE_MSG As Long = WM_USER + 101

    ' Private state for the message pump
    Private hProxyWnd As LongPtr
    Private pOldWndProc As LongPtr
    Private hUniLogHandle As LongPtr

    ' Helper to convert C string pointer to VBA String
    Private Declare PtrSafe Function lstrlenA Lib "kernel32" (ByVal lpString As LongPtr) As Long
    Private Declare PtrSafe Sub lstrcpyA Lib "kernel32" (ByVal lpString1 As String, ByVal lpString2 As LongPtr)
#Else
    ' 32-bit Excel (Note: libunilog.dll must also be 32-bit)
    Private Declare Function UniLog_GetABIVersion Lib "libunilog.dll" () As Long
    Private Declare Function UniLog_Init Lib "libunilog.dll" (ByVal appName As String, ByVal configProfile As String, ByVal loggerProfile As String, ByVal logLevel As Long, ByVal useLocalNotifier As Long, ByVal configHandle As Long) As Long
    Private Declare Sub UniLog_Close Lib "libunilog.dll" (ByVal handle As Long)
    Private Declare Sub UniLog_FreeString Lib "libunilog.dll" (ByVal ptr As Long)
    Private Declare Function UniLog_Config_Get Lib "libunilog.dll" (ByVal handle As Long, ByVal section As String, ByVal key As String) As Long
    Private Declare Function UniLog_Config_GetInto Lib "libunilog.dll" (ByVal handle As Long, ByVal section As String, ByVal key As String, ByVal outBuf As String, ByVal capacity As Long, ByRef required As Long) As Long
    Private Declare Sub UniLog_Config_Set Lib "libunilog.dll" (ByVal handle As Long, ByVal section As String, ByVal key As String, ByVal value As String)
    Private Declare Function UniLog_Config_SetEx Lib "libunilog.dll" (ByVal handle As Long, ByVal section As String, ByVal key As String, ByVal value As String) As Long
    Private Declare Sub UniLog_LogWithMetadata Lib "libunilog.dll" (ByVal handle As Long, ByVal level As Long, ByVal msg As String, ByVal file As String, ByVal line As String, ByVal functionName As String, ByVal moduleName As String)
    Private Declare Function UniLog_GetLevelPtr Lib "libunilog.dll" (ByVal handle As Long) As Long
    Private Declare Sub UniLog_SetLevel Lib "libunilog.dll" (ByVal handle As Long, ByVal level As Long)
    Private Declare Function UniLog_GetLevel Lib "libunilog.dll" (ByVal handle As Long) As Long
    Private Declare Sub UniLog_AddMetadata Lib "libunilog.dll" (ByVal handle As Long, ByVal key As String, ByVal value As String)
    Private Declare Sub UniLog_SetMetadata Lib "libunilog.dll" (ByVal handle As Long, ByVal jsonMetadata As String)
    Private Declare Sub UniLog_Flush Lib "libunilog.dll" (ByVal handle As Long)
    Private Declare Function UniLog_FlushEx Lib "libunilog.dll" (ByVal handle As Long) As Long

    ' EMBEDDED DISTCONF C ABI v1 COMPATIBILITY LAYER
    Private Declare Function DistConf_GetABIVersion Lib "libunilog.dll" () As Long
    Private Declare Sub DistConf_FreeString Lib "libunilog.dll" (ByVal ptr As Long)
    Private Declare Function DistConf_New Lib "libunilog.dll" (ByVal profile As String) As Long
    Private Declare Sub DistConf_Close Lib "libunilog.dll" (ByVal handle As Long)
    Private Declare Function DistConf_Get Lib "libunilog.dll" (ByVal handle As Long, ByVal section As String, ByVal key As String) As Long
    Private Declare Function DistConf_Set Lib "libunilog.dll" (ByVal handle As Long, ByVal section As String, ByVal key As String, ByVal value As String) As Long
    Private Declare Function DistConf_Sync Lib "libunilog.dll" (ByVal handle As Long) As Long
    Private Declare Function DistConf_GetAddress Lib "libunilog.dll" (ByVal handle As Long, ByVal capability As String) As Long
    Private Declare Function DistConf_GetGRPCAddress Lib "libunilog.dll" (ByVal handle As Long, ByVal capability As String) As Long
    Private Declare Function DistConf_GetRESTAddress Lib "libunilog.dll" (ByVal handle As Long, ByVal capability As String) As Long
    Private Declare Function DistConf_GetCapability Lib "libunilog.dll" (ByVal handle As Long, ByVal capability As String) As Long
    Private Declare Function DistConf_GetFullConfig Lib "libunilog.dll" (ByVal handle As Long) As Long
    Private Declare Function DistConf_GetLastError Lib "libunilog.dll" () As Long
    Private Declare Function DistConf_GetLastErrorCode Lib "libunilog.dll" () As Long
    Private Declare Function DistConf_Decrypt Lib "libunilog.dll" (ByVal handle As Long, ByVal ciphertext As String) As Long
    Private Declare Function DistConf_IsValid Lib "libunilog.dll" (ByVal handle As Long) As Long
    Private Declare Function DistConf_ApplyFileOverride Lib "libunilog.dll" (ByVal handle As Long, ByVal filename As String) As Long
    Private Declare Function DistConf_ValidateMandatoryServices Lib "libunilog.dll" (ByVal handle As Long) As Long
    Private Declare Function DistConf_ShareConfig Lib "libunilog.dll" (ByVal handle As Long, ByVal jsonData As String) As Long
    Private Declare Sub DistConf_OnLiveConfUpdate Lib "libunilog.dll" (ByVal handle As Long, ByVal callback As Long)
    Private Declare Sub DistConf_OnRegistryUpdate Lib "libunilog.dll" (ByVal handle As Long, ByVal callback As Long)

    Private Const UNILOG_ABI_VERSION As Long = 2
    Private Const DISTCONF_ABI_VERSION As Long = 1
    Private Const UNILOG_OK As Long = 0
    Private Const UNILOG_ERR_BUFFER_TOO_SMALL As Long = 5
#End If

' -----------------------------------------------------------------------------------------------

' Shared Log Levels
Public Enum UniLogLevel
    Level_DEBUG = 1
    Level_STREAM = 2
    Level_INFO = 3
    Level_LOGON = 4
    Level_LOGOUT = 5
    Level_TRADE = 6
    Level_SCHEDULE = 7
    Level_REPORT = 8
    Level_WARNING = 9
    Level_ERROR = 10
    Level_CRITICAL = 11
End Enum

' -----------------------------------------------------------------------------------------------

' Helper to convert C-string pointer to VBA string
Private Function PtrToString(ByVal ptr As LongPtr) As String
    Dim length As Long
    Dim res As String
    If ptr = 0 Then
        PtrToString = ""
        Exit Function
    End If
    length = lstrlenA(ptr)
    res = Space$(length)
    lstrcpyA res, ptr
    PtrToString = res
End Function

' -----------------------------------------------------------------------------------------------
' VBA MESSAGE PUMP IMPLEMENTATION (Windows Only)
' -----------------------------------------------------------------------------------------------

' The Window Procedure that receives messages from the Go core.
' MUST be public and in a standard module to use AddressOf.
Public Function UniLog_WindowProc(ByVal hwnd As LongPtr, ByVal msg As Long, ByVal wParam As LongPtr, ByVal lParam As LongPtr) As LongPtr
    On Error Resume Next

    If msg = UNILOG_UPDATE_MSG Then
        ' lParam contains the pointer to the JSON string allocated by libunilog.dll
        Dim jsonUpdate As String
        jsonUpdate = PtrToString(lParam)

        ' Free the string using the shared library allocator (Asynchronous PostMessage transfer)
        UniLog_FreeString lParam

        ' Dispatch to the active listener if any
        Debug.Print "!!! UniLog Update Received: " & jsonUpdate

        UniLog_WindowProc = 0
        Exit Function
    End If

    ' Pass all other messages to the original window procedure
    UniLog_WindowProc = CallWindowProcA(pOldWndProc, hwnd, msg, wParam, lParam)
End Function

' -----------------------------------------------------------------------------------------------

' Initializes the hidden window and registers it with the Go core
Public Sub StartConfigWatcher(ByVal handle As LongPtr)
    If hProxyWnd <> 0 Then Exit Sub ' Guard: already running
    hUniLogHandle = handle

    ' 1. Create a "Message-Only" window (invisible, no graphical presence)
    hProxyWnd = CreateWindowExA(0, "Static", "UniLogProxy", 0, 0, 0, 0, 0, HWND_MESSAGE, 0, GetModuleHandleA(vbNullString), ByVal 0&)

    If hProxyWnd = 0 Then
        Debug.Print "!!! UniLog Error: Could not create Proxy Window"
        Exit Sub
    End If

    ' 2. Subclass the window to use our UniLog_WindowProc
    pOldWndProc = SetWindowLongPtrA(hProxyWnd, GWLP_WNDPROC, AddressOf UniLog_WindowProc)

    ' 3. Register our Window and the Specific Message ID with the Go DLL
    UniLog_RegisterVBAWindow handle, hProxyWnd, UNILOG_UPDATE_MSG

    Debug.Print "!!! UniLog: VBA Config Watcher Started (HWND: " & hProxyWnd & ")"
End Sub

' -----------------------------------------------------------------------------------------------

' Safely unregisters the window from Go, drains queued messages, and cleans up resources
Public Sub StopConfigWatcher()
    If hProxyWnd = 0 Then Exit Sub

    ' 1. Unregister HWND from Go FIRST so no new PostMessageA calls target this window
    If hUniLogHandle <> 0 Then
        UniLog_RegisterVBAWindow hUniLogHandle, 0, 0
    End If

    ' 2. Drain any already-queued UNILOG_UPDATE_MSG payloads and free their C strings
    Dim queuedMsg As WIN_MSG
    Do While PeekMessageA(queuedMsg, hProxyWnd, UNILOG_UPDATE_MSG, UNILOG_UPDATE_MSG, PM_REMOVE) <> 0
        If queuedMsg.lParam <> 0 Then
            UniLog_FreeString queuedMsg.lParam
        End If
    Loop

    ' 3. Restore the original window procedure (Essential for stability)
    SetWindowLongPtrA hProxyWnd, GWLP_WNDPROC, pOldWndProc

    ' 4. Terminate the window and clear module state
    DestroyWindow hProxyWnd

    hProxyWnd = 0
    pOldWndProc = 0
    hUniLogHandle = 0
    Debug.Print "!!! UniLog: VBA Config Watcher Stopped."
End Sub

' -----------------------------------------------------------------------------------------------
' WRAPPER FUNCTIONS
' -----------------------------------------------------------------------------------------------

' Retrieves a configuration value into a caller-owned VBA buffer via UniLog_Config_GetInto
Public Function GetConfig(ByVal handle As LongPtr, ByVal section As String, ByVal key As String, Optional ByVal defaultVal As String = "") As String
    Dim bufLen As LongPtr
    Dim required As LongPtr
    Dim buf As String
    Dim rc As Long
    Dim nulPos As Long

    bufLen = 256
    buf = String$(CLng(bufLen), vbNullChar)
    rc = UniLog_Config_GetInto(handle, section, key, buf, bufLen, required)

    If rc = UNILOG_ERR_BUFFER_TOO_SMALL And required > 0 Then
        bufLen = required
        buf = String$(CLng(bufLen), vbNullChar)
        rc = UniLog_Config_GetInto(handle, section, key, buf, bufLen, required)
    End If

    If rc <> UNILOG_OK Then
        GetConfig = defaultVal
        Exit Function
    End If

    nulPos = InStr(1, buf, vbNullChar)
    If nulPos > 0 Then
        GetConfig = Left$(buf, nulPos - 1)
    Else
        GetConfig = buf
    End If
End Function

' -----------------------------------------------------------------------------------------------

Public Function TrySetConfig(ByVal handle As LongPtr, ByVal section As String, ByVal key As String, ByVal value As String) As Boolean
    TrySetConfig = (UniLog_Config_SetEx(handle, section, key, value) = UNILOG_OK)
End Function

' -----------------------------------------------------------------------------------------------

Public Sub SetConfig(ByVal handle As LongPtr, ByVal section As String, ByVal key As String, ByVal value As String)
    Call TrySetConfig(handle, section, key, value)
End Sub

' -----------------------------------------------------------------------------------------------

Public Function Flush(ByVal handle As LongPtr) As Boolean
    Flush = (UniLog_FlushEx(handle) = UNILOG_OK)
End Function

' -----------------------------------------------------------------------------------------------

Public Function GetLevel(ByVal handle As LongPtr) As UniLogLevel
    GetLevel = CLng(UniLog_GetLevel(handle))
End Function

' -----------------------------------------------------------------------------------------------

Public Sub AddMetadata(ByVal handle As LongPtr, ByVal key As String, ByVal value As String)
    UniLog_AddMetadata handle, key, value
End Sub

' -----------------------------------------------------------------------------------------------
' DEMONSTRATION SUB
' -----------------------------------------------------------------------------------------------

Public Sub TestUniversalLogger()
    Dim handle As LongPtr
    Dim dbIp As String

    ' 1. Initialize the logger session
    handle = UniLog_Init("vba-app-demo", "standalone", "devel", Level_DEBUG, 0, 0)

    If handle = 0 Then
        MsgBox "Failed to initialize Universal Logger!", vbCritical
        Exit Sub
    End If

    ' 2. Metadata management
    AddMetadata handle, "version", "1.1.0"
    AddMetadata handle, "language", "vba"

    ' 3. Verify Log Level
    Debug.Print ">>> Initial Log Level: " & GetLevel(handle)

    ' 4. Log some messages
    UniLog_LogWithMetadata handle, Level_INFO, "Universal Logger initialized from Excel VBA", "UniversalLogger.bas", "240", "TestUniversalLogger", "VBA-Module"

    ' 5. Domain-specific levels
    UniLog_LogWithMetadata handle, Level_TRADE, "Simulated VBA trade execution", "UniversalLogger.bas", "243", "TestUniversalLogger", "VBA-Module"

    ' 6. Get configuration value (caller-owned buffer via UniLog_Config_GetInto)
    dbIp = GetConfig(handle, "database", "ip", "127.0.0.1")

    Debug.Print "Database IP from Config: " & dbIp
    UniLog_LogWithMetadata handle, Level_DEBUG, "Configured DB IP: " & dbIp, "UniversalLogger.bas", "249", "TestUniversalLogger", "VBA-Module"

    ' 7. Update configuration and flush explicitly
    If Not TrySetConfig(handle, "runtime", "last_run", Now()) Then
        Debug.Print "!!! UniLog: Failed to update runtime.last_run"
    End If
    Call Flush(handle)

    ' 8. Clean up
    UniLog_Close handle

    MsgBox "Logging complete! Check the logger output.", vbInformation
End Sub
