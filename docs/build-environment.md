# Build environment for this port

The kernel step on Linux needs a toolchain UniXNU builds from source: a patched clang, the
cctools-port Mach-O tools, `mig`, `iig`, the `xcrun`/`plutil`/`codesign` shims, and
`lzfse`. `scripts/linux/setup-toolchain.py` installs all of it, but it fetches six
repositories, and one of them (llvm-project) is a 2.7 GB tree.

This port is built in a UTM Ubuntu VM whose link to GitHub is too slow and too flaky for
those fetches. The procedure below is what actually works there; it is host-independent up
to the "Fetch on a faster host" step, which any machine with a working network can do.

## Result

| Item | Value |
| --- | --- |
| Target IPSW | `iPad_Pro_HFR_17.7.11_21H461_Restore.ipsw` |
| IPSW SHA-256 | `c84ad24b6981a859eec499b1802be9ac593acfd3dc0a185a76d06e4d767a1451` |
| IPSW bytes | `6835124840` |
| Sha-256 source | the Apple CDN's own `x-amz-meta-digest-sha256` response header |
| Install prefix | `/opt/unixnu-linux` |
| Build tree | `~/unixnu-build` (persistent, see below) |

Place the IPSW at `UniXNU/refer/iPad_Pro_HFR_17.7.11_21H461_Restore.ipsw`:
`scripts/build-original-system-trust.py` reads it from that exact path.

## Fetch on a faster host

`scripts/linux/setup-toolchain.py` pins six sources. Download each as a tarball rather
than letting the build host fetch it:

| Name | URL |
| --- | --- |
| llvm-project | `https://codeload.github.com/llvm/llvm-project/tar.gz/58c46bae21181fb4240cf964461bea738d96d50e` |
| cctools-port | `https://codeload.github.com/tpoechtrager/cctools-port/tar.gz/1030.6.3-ld64-956.6` |
| libdispatch | `https://codeload.github.com/swiftlang/swift-corelibs-libdispatch/tar.gz/refs/tags/swift-6.4.0-RELEASE` |
| bootstrap_cmds | `https://codeload.github.com/apple-oss-distributions/bootstrap_cmds/tar.gz/refs/tags/bootstrap_cmds-138` |
| iig-port | `https://codeload.github.com/Nyktis/iig-port/tar.gz/ea6d147d668ca15d490da638012243fcd705f30d` |
| lzfse | `https://codeload.github.com/lzfse/lzfse/tar.gz/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd` |

The cctools-port tag must be requested as a plain ref. `refs/tags/1030.6.3-ld64-956.6`
returns 404 from codeload even though the tag exists.

Extract each into `~/unixnu-src-mirror/<name>` (strip the one top-level directory) and run
`git init -q` in each, because the installer applies its LLVM patch with `git -C src apply`.

## Run the installer against the mirror

A wrapper around `setup-toolchain.py` makes three changes; the installer's own cmake and
ninja invocation, its patch application and its commit selection are untouched:

1. `git_checkout()` takes each tree from the mirror.
2. The build directory is `~/unixnu-build` instead of a `TemporaryDirectory`, so a build
   interrupted by a VM restart resumes from its existing ninja state.
3. An already applied `llvm-xnu-builtin-type.patch` is detected and skipped, which is what
   makes that resume path work.

Two measurements from this host decided the implementation, both worth keeping:

- **Copy vs rename.** `shutil.copytree` of llvm-project's ~135k files runs at 35 MB/min on
  this VM's storage, i.e. over an hour for 2.7 GB. `os.rename` within the same filesystem
  is instant. The mirror is therefore consumed by the build, which is acceptable because
  the tarballs stay on disk and re-extracting them is a two-minute operation.
- **git's low-speed abort.** Every `git clone` here failed with "Operation too slow. Less
  than 1000 bytes/sec transferred the last 60 seconds". That is git's own threshold, not a
  dead link; `git config --global http.lowSpeedLimit 0` and `http.lowSpeedTime 999999`
  turn it off and the same clones then complete.

Run it detached, because the build outlives an SSH session:

```sh
cd ~/UniXNU
sudo env UNIXNU_BUILD_HOME=/home/moe setsid nohup \
  python3 ~/run-toolchain.py -j 4 > ~/logs/toolchain.log 2>&1 &
```

`-j 4` on a 5-vCPU / 8.5 GiB VM. The build is a Release-with-assertions LLVM, so a single
large translation unit can take a couple of GiB on its own.

## DNS

The VM's uplink resolver (the UTM gateway, `192.168.64.1`) intermittently fails to resolve
`api.github.com`, answering with `No address associated with hostname`, while `1.1.1.1`
answers the same name correctly. That matters because the kernel step's
`scripts/prepare-xnu-source.py` reads the DriverKit directory listing from
`api.github.com` and then fetches each omitted header from `raw.githubusercontent.com`;
without a resolver the kernel build stops right after the patch series, before it compiles
anything.

```ini
# /etc/systemd/resolved.conf.d/unixnu-dns.conf
[Resolve]
DNS=1.1.1.1 8.8.8.8
FallbackDNS=9.9.9.9
```

```sh
sudo systemctl restart systemd-resolved
getent hosts api.github.com raw.githubusercontent.com github.com
```

The listing is cached under `<tree>/.cache/sources/`, so it is fetched once per tree. The
individual header downloads are not cached and need the resolver every time that cache is
rebuilt.

## Mu-Silicium submodules

`uefi-tb9707f` needs four Mu-Silicium submodules at the commits its gitlinks name:

| Path | Upstream |
| --- | --- |
| `Common/Mu` | `microsoft/mu_plus` |
| `Common/Mu_OEM_Sample` | `microsoft/mu_oem_sample` |
| `Silicium-ACPI` | `Project-Silicium/Silicium-ACPI` |
| `Silicon/Silicium/OpensslPkg/Library/OpensslLib/openssl` | `openssl/openssl` |

`unixnu build firmware` runs `git submodule update --init --depth 1` for the paths in
`[firmware] submodules`, so they must be present at those exact commits; the low-speed
setting above is what makes that succeed here.

## Ownership

The toolchain installer must run as root, so `~/unixnu-build` and everything it leaves
behind is root-owned. A plain `rm -rf` as the build user fails with "Permission denied" on
every file and leaves a partial tree that the next run will happily reuse. Clean it with
`sudo rm -rf ~/unixnu-build`.
