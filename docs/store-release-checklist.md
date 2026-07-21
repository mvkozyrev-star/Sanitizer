# Microsoft Store release checklist

## Foundation

- [x] Native WinUI 3 application project.
- [x] Single-project MSIX configuration.
- [x] No elevation requirement in the manifest.
- [x] User projects stored outside the installed package.
- [x] x64 and ARM64 declared as build targets.
- [ ] Replace development identity with reserved Partner Center identity.
- [x] Replace placeholder template artwork with final product artwork.

## Validation

- [ ] Build and test x64 package on a clean Windows 11 machine.
- [x] Confirm native dependency assets resolve and package for x64 and ARM64.
- [ ] Test the ARM64 package on physical ARM64 hardware.
- [ ] Test install, launch, update, repair, uninstall, and reinstall.
- [ ] Confirm uninstall retains user-selected project folders.
- [ ] Test controlled-folder-access denial and recovery messaging.
- [ ] Run Windows App Certification Kit with no failures.
- [ ] Complete keyboard, screen reader, contrast, text scaling, and high-DPI verification.

## Listing and policy

- [x] Draft the local-only privacy policy; add the verified publisher support contact to the Store listing.
- [x] Complete third-party license inventory and current NuGet vulnerability audit.
- [x] Publish accurate supported-format disclosure.
- [ ] Prepare Store screenshots, descriptions, and age ratings.
