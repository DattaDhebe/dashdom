package dashdom

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"
)

const site = "https://example.org"

// Run the test binary itself as a local CLI peer. This branch runs before
// testing parses flags, and never resolves an address or opens a socket.
func TestMain(m *testing.M) {
	if os.Getenv("DASHDOM_GO_FIXTURE") == "1" {
		os.Exit(fixture(os.Args[1:]))
	}
	os.Exit(m.Run())
}

func fixture(args []string) int {
	want := []string{"--https-only", "--allow-origin=" + site, "--json-errors", "navigate",
		"--no-js", "--text", "--limit", "3", "--"}
	if len(args) != len(want)+1 || !slices.Equal(args[:len(want)], want) {
		return 9
	}
	switch args[len(want)] {
	case site + "/read":
		fmt.Print(`{"url":"https://example.org/final","revision":9,"text":"猫é🦊","offset":0,"total":7,"next_offset":3,"match_offset":null}`)
	case site + "/empty":
		fmt.Print(`{"url":"https://example.org/empty","text":"","offset":0,"total":0}`)
	case site + "/too-long":
		fmt.Print(`{"url":"https://example.org/","text":"abcd","offset":0,"total":4}`)
	case site + "/inconsistent":
		fmt.Print(`{"url":"https://example.org/","text":"a","offset":0,"total":0}`)
	case site + "/external":
		fmt.Print(`{"url":"https://other.example.org/","text":"x","offset":0,"total":1}`)
	case site + "/missing":
		fmt.Print(`{"url":"https://example.org/","offset":0,"total":0}`)
	case site + "/trailing":
		fmt.Print(`{"url":"https://example.org/","text":"","offset":0,"total":0}{}`)
	case site + "/large":
		fmt.Print(strings.Repeat("x", 64*1024+1))
	case site + "/large-stderr":
		fmt.Fprint(os.Stderr, strings.Repeat("x", 4097))
	case site + "/policy":
		fmt.Fprint(os.Stderr, `{"diagnostic":{"code":"policy","hint":"private"}}`)
		return 1
	case site + "/error":
		fmt.Fprint(os.Stderr, "private")
		return 1
	case site + "/stall":
		time.Sleep(30 * time.Second)
	default:
		return 8
	}
	return 0
}

func localClient(t *testing.T) Client {
	t.Helper()
	binary, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("DASHDOM_GO_FIXTURE", "1")
	return Client{Binary: binary, Origin: "https://EXAMPLE.org:443/"}
}

func TestRead(t *testing.T) {
	c := localClient(t)
	ctx := context.Background()
	page, err := c.Read(ctx, site+"/read", 3)
	if err != nil || page != (Page{URL: site + "/final", Text: "猫é🦊", Total: 7}) {
		t.Fatalf("unexpected page %+v, error %v", page, err)
	}
	empty, err := c.Read(ctx, site+"/empty", 3)
	if err != nil || empty != (Page{URL: site + "/empty"}) {
		t.Fatalf("unexpected empty page %+v, error %v", empty, err)
	}
}

func TestInvalidInput(t *testing.T) {
	c := localClient(t)
	check := func(client Client, address string, limit int) {
		t.Helper()
		if _, err := client.Read(context.Background(), address, limit); !errors.Is(err, ErrInput) {
			t.Errorf("expected input error, got %v", err)
		}
	}
	for _, address := range []string{
		"http://example.org", "https://other.example.org", "https://example.org:444",
		"https://user@example.org", "https://@example.org", site + "/?private", site + "#",
		site + "/bad path", site + "/\n", site + "/\\", site + "/" + strings.Repeat("x", 8192),
	} {
		check(c, address, 3)
	}
	for _, origin := range []string{"", site + "/page", site + ":0", site + ":65536", "https://*.org"} {
		bad := c
		bad.Origin = origin
		check(bad, site, 3)
	}
	check(Client{Binary: "dashdom", Origin: site}, site, 3)
	check(c, site, 0)
	check(c, site, 4001)
	c.Timeout = 71 * time.Second
	check(c, site, 3)
}

func TestOrigins(t *testing.T) {
	for raw, want := range map[string]string{
		"https://EXAMPLE.org:443/":    site,
		"https://example.org:8443":    site + ":8443",
		"https://[2001:db8::1]:8443/": "https://[2001:db8::1]:8443",
		"https://127.1":               "",
		"https://0x7f000001":          "",
		"https://example.org.":        "",
		"https://example.org:":        "",
		"https://example.org/%2F":     "",
	} {
		if got := exactOrigin(raw, true); got != want {
			t.Errorf("origin %q gave %q, want %q", raw, got, want)
		}
	}
}

func TestWorkerErrors(t *testing.T) {
	c := localClient(t)
	for path, want := range map[string]error{
		"too-long": ErrResponse, "inconsistent": ErrResponse, "external": ErrResponse,
		"missing": ErrResponse, "trailing": ErrResponse, "large": ErrOutput,
		"large-stderr": ErrOutput, "policy": ErrPolicy, "error": ErrBrowser,
	} {
		page, err := c.Read(context.Background(), site+"/"+path, 3)
		if page != (Page{}) || err != want {
			t.Errorf("%s produced page %+v, error %v", path, page, err)
		}
	}
}

func TestCancellation(t *testing.T) {
	c := localClient(t)
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := c.Read(ctx, site+"/read", 3); !errors.Is(err, context.Canceled) {
		t.Fatal(err)
	}
	c.Timeout = 100 * time.Millisecond
	if _, err := c.Read(context.Background(), site+"/stall", 3); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatal(err)
	}
}

func TestNativeOffline(t *testing.T) {
	binary := os.Getenv("DASHDOM_TEST_BINARY")
	if binary == "" {
		t.Skip("set DASHDOM_TEST_BINARY to a trusted absolute executable path")
	}
	if !filepath.IsAbs(binary) {
		t.Fatal("DASHDOM_TEST_BINARY must be absolute")
	}
	// The native origin policy rejects this literal during argument validation.
	c := Client{Binary: binary, Origin: "https://127.0.0.1"}
	if _, err := c.Read(context.Background(), c.Origin+"/", 3); !errors.Is(err, ErrPolicy) {
		t.Fatalf("expected native policy error, got %v", err)
	}
}
