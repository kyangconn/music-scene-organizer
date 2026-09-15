package cli

import (
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRunScanWithoutRootsExplainsTheFix(t *testing.T) {
	path := writeConfigFile(t, "scan:\n  extensions: [.mp3]\n")

	var stdout, stderr bytes.Buffer
	err := Run([]string{"scan", "--config", path}, &stdout, &stderr)
	if err == nil {
		t.Fatal("Run returned nil error without configured roots")
	}
	if !strings.Contains(err.Error(), "no scan roots configured") {
		t.Errorf("error = %q, want it to explain the missing roots", err)
	}
	if !strings.Contains(err.Error(), path) {
		t.Errorf("error = %q, want it to name the configuration file", err)
	}
}

func TestRunScanRejectsMissingRoot(t *testing.T) {
	dir := t.TempDir()
	path := writeConfigFile(t, "roots:\n  - path: "+filepath.Join(dir, "absent")+"\n")

	var stdout, stderr bytes.Buffer
	err := Run([]string{"scan", "--config", path}, &stdout, &stderr)
	if err == nil {
		t.Fatal("Run returned nil error for a missing root")
	}
	if !strings.Contains(err.Error(), "absent") {
		t.Errorf("error = %q, want it to name the missing root", err)
	}
}

func TestRunScanReportsTracksAsJSON(t *testing.T) {
	root := t.TempDir()
	writeTestFile(t, filepath.Join(root, "album", "one.mp3"), 100)
	writeTestFile(t, filepath.Join(root, "album", "two.flac"), 200)
	writeTestFile(t, filepath.Join(root, "notes.txt"), 10)

	path := writeConfigFile(t, "roots:\n  - path: "+root+"\nscan:\n  min_file_age_seconds: 0\n")

	var stdout, stderr bytes.Buffer
	if err := Run([]string{"scan", "--config", path, "--json"}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}

	var report struct {
		Roots []struct {
			Path   string `json:"path"`
			Tracks int    `json:"tracks"`
			Bytes  int64  `json:"bytes"`
		} `json:"roots"`
		Tracks []struct {
			Path string `json:"path"`
			Size int64  `json:"size"`
		} `json:"tracks"`
		Summary struct {
			Tracks int   `json:"tracks"`
			Bytes  int64 `json:"bytes"`
			Issues int   `json:"issues"`
		} `json:"summary"`
	}
	if err := json.Unmarshal(stdout.Bytes(), &report); err != nil {
		t.Fatalf("decode report: %v\n%s", err, stdout.String())
	}

	if report.Summary.Tracks != 2 {
		t.Errorf("Summary.Tracks = %d, want 2", report.Summary.Tracks)
	}
	if report.Summary.Bytes != 300 {
		t.Errorf("Summary.Bytes = %d, want 300", report.Summary.Bytes)
	}
	if report.Summary.Issues != 0 {
		t.Errorf("Summary.Issues = %d, want 0", report.Summary.Issues)
	}
	if len(report.Roots) != 1 || report.Roots[0].Tracks != 2 {
		t.Errorf("Roots = %+v, want one root with 2 tracks", report.Roots)
	}
	for _, track := range report.Tracks {
		if strings.HasSuffix(track.Path, "notes.txt") {
			t.Errorf("report includes the non-audio file %q", track.Path)
		}
	}
}

func TestRunScanListsTracksInHumanReport(t *testing.T) {
	root := t.TempDir()
	track := filepath.Join(root, "one.mp3")
	writeTestFile(t, track, 100)

	path := writeConfigFile(t, "roots:\n  - path: "+root+"\nscan:\n  min_file_age_seconds: 0\n")

	var stdout, stderr bytes.Buffer
	if err := Run([]string{"scan", "--config", path, "--list"}, &stdout, &stderr); err != nil {
		t.Fatalf("Run returned error: %v", err)
	}
	out := stdout.String()
	if !strings.Contains(out, "Scanned 1 root") {
		t.Errorf("output does not summarise the scan:\n%s", out)
	}
	if !strings.Contains(out, track) {
		t.Errorf("output does not list %q:\n%s", track, out)
	}
}

func TestHumanBytes(t *testing.T) {
	tests := []struct {
		in   int64
		want string
	}{
		{in: 0, want: "0 B"},
		{in: 1023, want: "1023 B"},
		{in: 1024, want: "1.0 KiB"},
		{in: 5 * 1024 * 1024, want: "5.0 MiB"},
		{in: 3 * 1024 * 1024 * 1024, want: "3.0 GiB"},
	}
	for _, test := range tests {
		if got := humanBytes(test.in); got != test.want {
			t.Errorf("humanBytes(%d) = %q, want %q", test.in, got, test.want)
		}
	}
}

func writeTestFile(t *testing.T, path string, size int) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
		t.Fatalf("create directory for %s: %v", path, err)
	}
	if err := os.WriteFile(path, make([]byte, size), 0o600); err != nil {
		t.Fatalf("write %s: %v", path, err)
	}
}
