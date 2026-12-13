# Changelog

## [2.0.1] - 2026-12-13

### Fixed
- Corrected Android SDK command-line tools ZIP extraction so a fresh SDK installation extracts the downloaded archive through the bounded, path-safe ZIP extraction helper.

### Notes
- This release includes the Android SDK extraction correction in the source used to build the Windows executable.
- Automated tests and the Windows packaging workflow are run before publication. The test suite does not perform a full end-to-end Android SDK download or build for every Android project.
- The Windows executable is not code-signed. Review the release checksum and the security notes in the README before running it.

## [2.0.0]
- Initial Windows standalone executable release.
