// Package buildinfo exposes version metadata for the mso binary.
package buildinfo

// Version is the human-readable build version. Release builds override it with
//
//	-ldflags "-X github.com/kyangconn/music-scene-organizer/internal/buildinfo.Version=<version>"
var Version = "0.1.0-dev"
