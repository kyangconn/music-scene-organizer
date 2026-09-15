// Command mso is the local music scene organizer.
//
// It scans controlled local directories, derives explainable scene presets from
// metadata and optional audio evidence, and exports the result as playlists a
// desktop player can import directly. It is local-first: source audio files are
// never moved, rewritten, or deleted, and no network service is required for
// scanning, classifying, or exporting.
package main

import (
	"fmt"
	"os"

	"github.com/kyangconn/music-scene-organizer/internal/cli"
)

func main() {
	if err := cli.Run(os.Args[1:], os.Stdout, os.Stderr); err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v\n", cli.ProgramName, err)
		os.Exit(1)
	}
}
