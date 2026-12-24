; One-boot GUI entry. No CRT, console, Python or third-party runtime required.
; Build only with FASM. Never execute on the development host.
;
; Two roles, selected by the command line winlogon passes:
;   "entry.exe"                -> stands in for SYSTEM\Setup\CmdLine (oobe\windeploy.exe)
;   "entry.exe" /respecialize  -> stands in for SYSTEM\Setup\RespecializeCmdLine
;                                 (Sysprep\sysprep.exe /respecialize /quiet), which current
;                                 Windows runs BEFORE CmdLine and which is where the
;                                 "getting devices ready" stage actually happens.
; In both roles the stock value is put back first, the optional image is started,
; then the stock program runs and its exit code is returned unchanged.
format PE64 GUI 6.0
entry start
stack 100000h,1000h
include '../build/native-setup-entry/compiler/fasm/INCLUDE/win64a.inc'

READY_WAIT_MS = 10000

macro note text {
  lea rsi,[text]
  mov edi,text#.size
  call write_note
}

; current_command <- REG value `name`, always NUL terminated. eax = status.
macro read_string name {
  mov dword [value_bytes],65534
  invoke RegQueryValueExW,[key_handle],name,0,value_type,current_command,value_bytes
  mov ebx,eax
  test eax,eax
  jnz @f
  mov eax,[value_bytes]
  and eax,0FFFEh
  lea rdx,[current_command]
  mov word [rdx+rax],0
@@:
  mov eax,ebx
}

; Safety net: never leave RespecializeCmdLine pointing at this file.
macro release_respecialize {
  local done
  read_string respecialize_name
  test eax,eax
  jnz done
  cmp dword [value_type],1
  jne done
  invoke lstrcmpiW,current_command,expected_respecialize
  test eax,eax
  jnz done
  invoke RegSetValueExW,[key_handle],respecialize_name,0,1,respecialize_default,respecialize_default.size
  test eax,eax
  jnz done
  note respecialize_released
done:
}

section '.text' code readable executable
start:
  sub rsp,8
  invoke GetModuleFileNameW,0,self_path,32768
  test eax,eax
  jz invalid_entry
  cmp eax,32000
  ja invalid_entry
  mov [self_length],eax
  invoke GetSystemDirectoryW,system_dir,32768
  test eax,eax
  jz invalid_entry
  cmp eax,32000
  ja invalid_entry
  invoke lstrcpyW,native_path,system_dir
  invoke lstrcatW,native_path,native_suffix
  invoke lstrcpyW,sysprep_path,system_dir
  invoke lstrcatW,sysprep_path,sysprep_suffix
  invoke lstrcpyW,expected_command,quote
  invoke lstrcatW,expected_command,self_path
  invoke lstrcatW,expected_command,quote
  invoke lstrcpyW,expected_respecialize,expected_command
  invoke lstrcatW,expected_respecialize,respecialize_switch
  invoke lstrcpyW,folder,self_path
  mov eax,[self_length]
find_slash:
  dec eax
  js invalid_entry
  lea rdx,[folder]
  cmp word [rdx+rax*2],5Ch
  jne find_slash
  mov word [rdx+rax*2+2],0
  invoke lstrcpyW,log_path,folder
  invoke lstrcatW,log_path,log_name

  ; Role: does the command line end with " /respecialize"?
  invoke GetCommandLineW
  mov [command_line],rax
  invoke lstrlenW,rax
  cmp eax,respecialize_switch.length
  jb setup_mode
  sub eax,respecialize_switch.length
  mov rdx,[command_line]
  lea rax,[rdx+rax*2]
  invoke lstrcmpiW,rax,respecialize_switch
  test eax,eax
  jz respecialize_mode

setup_mode:
  ; Refuse ordinary execution outside Windows Setup.
  invoke RegOpenKeyExW,-2147483646,setup_key,0,3,key_handle
  test eax,eax
  jnz invalid_entry
  mov dword [value_bytes],4
  invoke RegQueryValueExW,[key_handle],setup_flag,0,value_type,setup_state,value_bytes
  test eax,eax
  jnz close_invalid
  cmp dword [value_type],4
  jne close_invalid
  cmp dword [setup_state],1
  jne close_invalid
  note entered
  read_string cmdline_name
  test eax,eax
  jnz unknown_entry
  cmp dword [value_type],1
  jne unknown_entry
  invoke lstrcmpiW,current_command,expected_command
  test eax,eax
  jnz unknown_entry
  invoke RegSetValueExW,[key_handle],cmdline_name,0,1,native_default,native_default.size
  test eax,eax
  jnz restore_failed
  note restored
  release_respecialize
  invoke RegCloseKey,[key_handle]
  mov [key_handle],0
  jmp optional_image

respecialize_mode:
  mov dword [mode],1
  note respecialize_entered
  invoke RegOpenKeyExW,-2147483646,setup_key,0,3,key_handle
  test eax,eax
  jz respecialize_key_open
  invoke RegOpenKeyExW,-2147483646,setup_key,0,1,key_handle
  test eax,eax
  jnz invalid_entry
respecialize_key_open:
  ; Put the stock command back before anything optional happens.
  read_string respecialize_name
  test eax,eax
  jnz respecialize_check_pending
  cmp dword [value_type],1
  jne respecialize_check_pending
  invoke lstrcmpiW,current_command,expected_respecialize
  test eax,eax
  jnz respecialize_check_pending
  mov dword [owned],1
  invoke RegSetValueExW,[key_handle],respecialize_name,0,1,respecialize_default,respecialize_default.size
  test eax,eax
  jnz respecialize_restore_failed
  note respecialize_restored
  jmp respecialize_check_pending
respecialize_restore_failed:
  note respecialize_restore_error
respecialize_check_pending:
  mov dword [value_bytes],4
  mov dword [flag_value],0
  invoke RegQueryValueExW,[key_handle],respecialize_flag,0,value_type,flag_value,value_bytes
  test eax,eax
  jnz respecialize_check_state
  cmp dword [flag_value],0
  je respecialize_check_state
  mov dword [pending],1
respecialize_check_state:
  mov dword [value_bytes],4
  mov dword [setup_state],0
  invoke RegQueryValueExW,[key_handle],setup_flag,0,value_type,setup_state,value_bytes
  test eax,eax
  jz respecialize_state_read
  mov dword [setup_state],0
respecialize_state_read:
  invoke RegCloseKey,[key_handle]
  mov [key_handle],0
  ; Run the stock respecialize only when Windows asked for it: either this file
  ; was the registered command, or the Respecialize flag is set. A manual launch
  ; on an ordinary system does nothing at all.
  mov eax,[owned]
  or eax,[pending]
  jnz respecialize_requested
  note respecialize_not_requested
  invoke ExitProcess,2
respecialize_requested:
  cmp dword [setup_state],1
  je optional_image
  note respecialize_outside_setup
  jmp run_respecialize

optional_image:
  ; Use the current window station/thread desktop for both child processes.
  ; No OpenInputDesktop, SwitchDesktop, token copying or desktop ACL changes.
  mov dword [startup],104
  invoke GetProcessWindowStation
  invoke GetUserObjectInformationW,rax,2,station_name,1024,object_bytes
  test eax,eax
  jz start_image
  invoke GetCurrentThreadId
  invoke GetThreadDesktop,eax
  invoke GetUserObjectInformationW,rax,2,desktop_name,1024,object_bytes
  test eax,eax
  jz start_image
  invoke lstrcpyW,desktop_path,station_name
  invoke lstrcatW,desktop_path,slash
  invoke lstrcatW,desktop_path,desktop_name
  lea rax,[desktop_path]
  mov qword [startup+16],rax
  ; Record the inherited identity in a BOM-marked UTF-16 text file.
  invoke lstrcpyW,helper_path,folder
  invoke lstrcatW,helper_path,desktop_log_name
  invoke CreateFileW,helper_path,40000000h,3,0,2,80h,0
  cmp rax,-1
  je start_image
  mov [log_handle],rax
  invoke WriteFile,rax,bom,2,bytes_written,0
  invoke lstrlenW,desktop_path
  shl eax,1
  invoke WriteFile,[log_handle],desktop_path,eax,bytes_written,0
  invoke CloseHandle,[log_handle]
start_image:
  ; The image signals this event after its first completed paint.
  invoke CreateEventW,0,1,0,ready_name
  mov [ready_event],rax
  invoke lstrcpyW,helper_path,folder
  invoke lstrcatW,helper_path,helper_name
  invoke lstrcpyW,command,quote
  invoke lstrcatW,command,helper_path
  invoke lstrcatW,command,helper_args
  invoke CreateProcessW,helper_path,command,0,0,0,08000000h,0,folder,startup,child
  test eax,eax
  jz image_failed
  invoke CloseHandle,[child+8]
  note image_started
  ; Bounded wait so the image is on screen before the native text appears.
  ; Ends early when the image is ready or its process has gone; never blocks
  ; deployment for longer than READY_WAIT_MS.
  mov rax,[ready_event]
  test rax,rax
  jz image_wait_done
  mov [wait_handles],rax
  mov rax,qword [child]
  mov [wait_handles+8],rax
  invoke WaitForMultipleObjects,2,wait_handles,0,READY_WAIT_MS
  test eax,eax
  jz image_wait_ready
  cmp eax,1
  je image_wait_ended
  note image_not_ready
  jmp image_wait_done
image_wait_ready:
  note image_ready
  jmp image_wait_done
image_wait_ended:
  note image_ended
image_wait_done:
  invoke CloseHandle,[child]
  jmp image_done
image_failed:
  note image_unavailable
image_done:
  mov rax,[ready_event]
  test rax,rax
  jz image_event_closed
  invoke CloseHandle,rax
  mov [ready_event],0
image_event_closed:
  cmp dword [mode],1
  je run_respecialize
  jmp native_setup

unknown_entry:
  note ownership_changed
  jmp close_then_native
restore_failed:
  note restore_error
close_then_native:
  release_respecialize
  invoke RegCloseKey,[key_handle]
  mov [key_handle],0
native_setup:
  ; Native deployment must not depend on optional graphics succeeding.
  mov dword [startup],104
  invoke lstrcpyW,command,quote
  invoke lstrcatW,command,native_path
  invoke lstrcatW,command,quote
  note deploying
  invoke CreateProcessW,native_path,command,0,0,0,0,0,0,startup,child
  test eax,eax
  jz native_failed
  invoke CloseHandle,[child+8]
  invoke WaitForSingleObject,[child],0FFFFFFFFh
  cmp eax,0
  jne native_failed_close
  invoke GetExitCodeProcess,[child],exit_code
  test eax,eax
  jz native_failed_close
  invoke CloseHandle,[child]
  note completed
  invoke ExitProcess,[exit_code]
native_failed_close:
  invoke CloseHandle,[child]
native_failed:
  note native_error
  invoke MessageBoxW,0,error_message,error_title,10h
  invoke ExitProcess,1

run_respecialize:
  ; Stock respecialize, started from System32 exactly as its relative
  ; registry form expects. Its exit code is passed back untouched.
  mov dword [startup],104
  invoke lstrcpyW,command,quote
  invoke lstrcatW,command,sysprep_path
  invoke lstrcatW,command,respecialize_args
  note respecialize_running
  invoke CreateProcessW,sysprep_path,command,0,0,0,0,0,system_dir,startup,child
  test eax,eax
  jz respecialize_failed
  invoke CloseHandle,[child+8]
  invoke WaitForSingleObject,[child],0FFFFFFFFh
  cmp eax,0
  jne respecialize_failed_close
  invoke GetExitCodeProcess,[child],exit_code
  test eax,eax
  jz respecialize_failed_close
  invoke CloseHandle,[child]
  note respecialize_returned
  invoke ExitProcess,[exit_code]
respecialize_failed_close:
  invoke CloseHandle,[child]
respecialize_failed:
  ; The stock command is already back in the registry, so the next boot runs
  ; it directly. No message box here: nothing may block this early stage.
  note respecialize_error
  invoke ExitProcess,1

close_invalid:
  invoke RegCloseKey,[key_handle]
invalid_entry:
  invoke ExitProcess,2

; rsi = ASCII text, edi = length. Appends "<local time> <text>" to the log.
write_note:
  sub rsp,8
  invoke CreateFileW,log_path,4,3,0,4,80h,0
  cmp rax,-1
  je .done
  mov [log_handle],rax
  invoke GetLocalTime,time_now
  movzx r8d,word [time_now]
  movzx r9d,word [time_now+2]
  movzx r10d,word [time_now+6]
  movzx r11d,word [time_now+8]
  movzx r12d,word [time_now+10]
  movzx r13d,word [time_now+12]
  movzx r14d,word [time_now+14]
  invoke wsprintfA,time_text,time_format,r8,r9,r10,r11,r12,r13,r14
  invoke WriteFile,[log_handle],time_text,eax,bytes_written,0
  invoke WriteFile,[log_handle],rsi,edi,bytes_written,0
  invoke CloseHandle,[log_handle]
.done:
  add rsp,8
  ret

section '.data' data readable writeable
  native_suffix du '\oobe\windeploy.exe',0
  native_default du 'oobe\windeploy.exe',0
  native_default.size = $-native_default
  sysprep_suffix du '\Sysprep\sysprep.exe',0
  respecialize_default du 'Sysprep\sysprep.exe /respecialize /quiet',0
  respecialize_default.size = $-respecialize_default
  respecialize_switch du ' /respecialize',0
  respecialize_switch.length = ($-respecialize_switch)/2-1
  respecialize_args du '" /respecialize /quiet',0
  setup_key du 'SYSTEM\Setup',0
  setup_flag du 'SystemSetupInProgress',0
  cmdline_name du 'CmdLine',0
  respecialize_name du 'RespecializeCmdLine',0
  respecialize_flag du 'Respecialize',0
  helper_name du 'display.exe',0
  helper_args du '" --setup-background-early-launch',0
  ready_name du 'Local\JYSetupBackgroundReady',0
  quote du '"',0
  slash du '\',0
  log_name du 'native-entry.log',0
  desktop_log_name du 'native-desktop.txt',0
  bom dw 0FEFFh
  error_title du 'JY setup entry',0
  error_message du 'Windows deployment could not be started or confirmed. Preserve native-entry.log and restore the VM snapshot if necessary.',0
  time_format db '%04u-%02u-%02u %02u:%02u:%02u.%03u ',0
  entered db 'native_entry_reached',13,10
  entered.size = $-entered
  restored db 'native_entry_restored',13,10
  restored.size = $-restored
  image_started db 'optional_image_started',13,10
  image_started.size = $-image_started
  image_ready db 'optional_image_first_paint_confirmed',13,10
  image_ready.size = $-image_ready
  image_ended db 'optional_image_process_ended_before_ready',13,10
  image_ended.size = $-image_ended
  image_not_ready db 'optional_image_not_ready_within_wait',13,10
  image_not_ready.size = $-image_not_ready
  image_unavailable db 'optional_image_unavailable',13,10
  image_unavailable.size = $-image_unavailable
  ownership_changed db 'entry_ownership_changed_native_fallback',13,10
  ownership_changed.size = $-ownership_changed
  restore_error db 'entry_restore_failed_native_fallback',13,10
  restore_error.size = $-restore_error
  deploying db 'native_deployment_starting',13,10
  deploying.size = $-deploying
  completed db 'native_deployment_returned',13,10
  completed.size = $-completed
  native_error db 'native_deployment_failed',13,10
  native_error.size = $-native_error
  respecialize_entered db 'respecialize_entry_reached',13,10
  respecialize_entered.size = $-respecialize_entered
  respecialize_restored db 'respecialize_entry_restored',13,10
  respecialize_restored.size = $-respecialize_restored
  respecialize_released db 'respecialize_entry_released_by_setup_entry',13,10
  respecialize_released.size = $-respecialize_released
  respecialize_restore_error db 'respecialize_entry_restore_failed',13,10
  respecialize_restore_error.size = $-respecialize_restore_error
  respecialize_not_requested db 'respecialize_not_requested_nothing_started',13,10
  respecialize_not_requested.size = $-respecialize_not_requested
  respecialize_outside_setup db 'respecialize_outside_setup_image_skipped',13,10
  respecialize_outside_setup.size = $-respecialize_outside_setup
  respecialize_running db 'native_respecialize_starting',13,10
  respecialize_running.size = $-respecialize_running
  respecialize_returned db 'native_respecialize_returned',13,10
  respecialize_returned.size = $-respecialize_returned
  respecialize_error db 'native_respecialize_failed',13,10
  respecialize_error.size = $-respecialize_error

section '.bss' readable writeable
  self_path rw 32768
  folder rw 32768
  helper_path rw 32768
  system_dir rw 32768
  native_path rw 32768
  sysprep_path rw 32768
  log_path rw 32768
  command rw 32768
  expected_command rw 32768
  expected_respecialize rw 32768
  current_command rw 32768
  station_name rw 512
  desktop_name rw 512
  desktop_path rw 1024
  startup rb 104
  ; PROCESS_INFORMATION. Must be declared as qwords: the fastcall macro sizes a
  ; memory argument from its label, so a byte label would pass only 8 bits of
  ; the handle to CloseHandle/WaitForSingleObject/GetExitCodeProcess.
  child rq 3
  time_now rb 16
  time_text rb 64
  wait_handles rq 2
  command_line rq 1
  ready_event rq 1
  key_handle rq 1
  log_handle rq 1
  self_length rd 1
  object_bytes rd 1
  value_bytes rd 1
  value_type rd 1
  setup_state rd 1
  flag_value rd 1
  mode rd 1
  owned rd 1
  pending rd 1
  bytes_written rd 1
  exit_code rd 1

section '.idata' import data readable writeable
  library kernel32,'kernel32.dll',advapi32,'advapi32.dll',user32,'user32.dll'
  import kernel32,GetModuleFileNameW,'GetModuleFileNameW',GetSystemDirectoryW,'GetSystemDirectoryW',\
    lstrcpyW,'lstrcpyW',lstrcatW,'lstrcatW',lstrcmpiW,'lstrcmpiW',lstrlenW,'lstrlenW',\
    CreateProcessW,'CreateProcessW',WaitForSingleObject,'WaitForSingleObject',\
    WaitForMultipleObjects,'WaitForMultipleObjects',CreateEventW,'CreateEventW',\
    GetExitCodeProcess,'GetExitCodeProcess',CloseHandle,'CloseHandle',ExitProcess,'ExitProcess',\
    CreateFileW,'CreateFileW',WriteFile,'WriteFile',GetCurrentThreadId,'GetCurrentThreadId',\
    GetCommandLineW,'GetCommandLineW',GetLocalTime,'GetLocalTime'
  import advapi32,RegOpenKeyExW,'RegOpenKeyExW',RegQueryValueExW,'RegQueryValueExW',\
    RegSetValueExW,'RegSetValueExW',RegCloseKey,'RegCloseKey'
  import user32,MessageBoxW,'MessageBoxW',GetProcessWindowStation,'GetProcessWindowStation',\
    GetThreadDesktop,'GetThreadDesktop',GetUserObjectInformationW,'GetUserObjectInformationW',\
    wsprintfA,'wsprintfA'

section '.reloc' fixups data readable discardable
