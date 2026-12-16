!macro customUnInit
  IfSilent routeflip_uninstall_notice_done
  MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION "Before uninstalling, use Restore setup in RouteFlip if OpenCode still uses its relay. Uninstall does not automatically restore OpenCode or delete your private relay settings/runtime. Removing the UI alone may leave OpenCode dependent on the relay." IDOK routeflip_uninstall_notice_done
  Abort
  routeflip_uninstall_notice_done:
!macroend
