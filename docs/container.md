# Run Echo Wall Clock in a container

- [Develop and test](#develop-and-test) for a quick image check or a short session with a real clock.
- [Run a clock service](#run-a-clock-service) for a clock that should stay in sync and reconnect after a restart.

For a real clock, run Docker on the Linux machine with the Bluetooth adapter, typically a Raspberry Pi. That machine is the **Bluetooth host** in this guide. A development build you make on your workstation is available to its Docker engine, so build again on the Bluetooth host when you move the test there.

## Develop and test

### Check the image on your workstation

From the root of your checkout, build the controller and run its help command. If help prints, the packaged entry point and its imports are working. This check is useful before moving to hardware because it only needs Docker. The container is removed after the command exits, and the `dev` tag lets you rebuild without replacing the service image.

```sh
docker build -t echo-wall-clock:dev . &&
  docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
    echo-wall-clock:dev --help
```

### Take a change to a real clock

On the Bluetooth host, [check Docker and the adapter](#check-the-bluetooth-host) and find the clock's address. Put the code you want to test on that host. If the host already has a regular deployment, use a separate checkout so the test can have its own code and log directory. Compose mounts `./logs` from the working directory, which is what keeps those files separate. If you are on a dedicated test host, your existing checkout is fine.

From that checkout, build the `dev` image with the command above and [prepare its log directory](#prepare-private-logs). To run the image with Bluetooth access, use [`compose.yaml`](../compose.yaml) for the host connections and create the small override below to select `echo-wall-clock:dev`. The helper supplies those files and a project name for every test command. Keep using that shell so the helper is available.

```sh
cat > compose.dev.local.yaml <<'YAML'
services:
  controller:
    image: echo-wall-clock:dev
YAML

dev_compose() {
  docker compose -p echo-wall-clock-dev -f compose.yaml -f compose.dev.local.yaml "$@"
}
```

#### Probe from the development container

Check Bluetooth from a temporary container with that configuration. The probe verifies access to BlueZ and checks whether the container can create an encrypted Bluetooth socket. Pairing and connecting to the clock happen in the session afterward.

```sh
dev_compose run --rm -T --pull never --entrypoint python3 controller - < scripts/probe-bluez.py
```

Proceed when the probe reports `BlueZ hci0 is powered` and `Encrypted RFCOMM socket is available`. If the probe fails, [resolve the error](#when-the-bluetooth-probe-fails) before continuing.

#### Run the session

Before the session, stop any regular controller running on this host from its deployment directory with `docker compose stop controller`. Every controller instance registers the same Bluetooth service with BlueZ, even when the Compose project or clock address differs.

The clock pairs with the host's Bluetooth adapter. If it is still paired with this adapter, the test container can reuse that pairing. If you take the clock to a different adapter, pairing there replaces its current pairing. If you're bringing a clock back from another adapter, [clear its stale pairing record](#pair-a-clock-again) first. If it needs pairing, hold the clock button until the center LED flashes amber just before you run the command. The foreground session starts connecting as soon as it launches.

Back in the test checkout, use the clock address you found and your local time zone in this 30-second session:

```sh
dev_compose run --rm --pull never controller \
  --address 00:11:22:33:44:55 --tz America/Chicago --listen 30
```

Look for `Connected (paired + encrypted).` followed by `>> timeinfo`. To observe periodic updates during one run, replace `--listen 30` with `--listen 90 --sync-every 20`.

Let the session finish or press Ctrl-C. The temporary container is removed, while the checkout keeps its logs and the host keeps the pairing. If the clock stayed paired with its regular host and you stopped its service, resume it from the deployment directory with `docker compose up -d --no-build --pull never controller`. If you paired the clock with a different adapter for the test, [clear the stale record and pair it again](#pair-a-clock-again) on its regular host before resuming normal use.

## Run a clock service

Set this up on the Bluetooth host that will stay with the clock. Start by [checking Docker and Bluetooth and finding the clock's address](#check-the-bluetooth-host). The service sends the host's time in your configured time zone when it connects, then every 30 minutes by default. Compose starts it again with Docker unless you have stopped it.

### Prepare the deployment directory

Use a directory you can keep for the life of the service. Compose normally uses its directory name as the project name, so returning to that directory lets future `up` commands update the same service. Put the project's files there by checking out a release tag or extracting the source archive from that release. If you download the archive, verify it against its accompanying checksum before extracting it. The source contains the Compose files and Bluetooth probe used below, including when you run a published image.

In that directory, copy the [example environment file](../.env.example).

```sh
test -e .env || cp .env.example .env
```

Edit `.env`. Set `CLOCK_ADDRESS` to the clock's Bluetooth address and `CLOCK_TZ` to a zone such as `America/Chicago`. Keep `CLOCK_SYNC_SECONDS=1800` for the default cadence. [Prepare the log directory](#prepare-private-logs) alongside `.env` so the container can write logs and your host account can read them.

### Choose an image

`COMPOSE_FILE` in `.env` lists the files Compose merges into the `controller` service, in order. [`compose.yaml`](../compose.yaml) defines the image build and the host connections. [`compose.sync.yaml`](../compose.sync.yaml) adds continuous sync and restarts. Use those two files to build from source, or add an override to select a published image. [Compose merge documentation](https://docs.docker.com/compose/how-tos/multiple-compose-files/merge/)

**To build from source**, keep the example's `COMPOSE_FILE=compose.yaml:compose.sync.yaml` and build the controller. If you already use an AppArmor overlay with this service, keep it at the end of the list.

```sh
docker compose build controller
```

**To use a published image**, take the complete `ghcr.io/…@sha256:…` reference from the same release and put it in `CLOCK_IMAGE` in `.env`. The digest identifies the exact image to pull. Create `compose.image.local.yaml` next to `.env` so the service uses that reference:

```yaml
services:
  controller:
    image: ${CLOCK_IMAGE:?Set CLOCK_IMAGE in .env}
```

Set `COMPOSE_FILE=compose.yaml:compose.sync.yaml:compose.image.local.yaml`. If the service already uses `compose.apparmor.yaml`, append it after the image override. Then pull the image. For a foreground session with a published image, see [Run a release image without Compose](#run-a-release-image-without-compose).

```sh
docker compose pull controller
```

### Probe from the service container

The host check established that the adapter is available on Linux. Now check that the service's container can reach BlueZ and create the encrypted Bluetooth socket it will use to send the time.

```sh
docker compose run --rm -T --pull never --entrypoint python3 controller - < scripts/probe-bluez.py
```

Proceed when the probe reports `BlueZ hci0 is powered` and `Encrypted RFCOMM socket is available`. If the probe fails, [resolve the error](#when-the-bluetooth-probe-fails) before starting the service.

### Start the service and verify time sync

Choose what to do with the clock before starting. If it's still paired with this adapter, leave it as is and give the controller time to reconnect. If you're moving it back from another host or Echo, [clear its stale pairing record](#pair-a-clock-again) first. For a clock that needs pairing, hold the clock button until the center LED flashes amber once the controller starts trying to connect.

```sh
docker compose up -d --no-build --pull never controller &&
  docker compose logs -f controller
```

Look for `Connected (paired + encrypted).` followed by `>> timeinfo`. Check the hands. They can take up to two minutes to move and may stay still if the time is already correct. Press Ctrl-C to exit the log view and leave the service running. To check scheduled sync, leave the service running for one configured interval after the initial update. With the default 30-minute interval, run the command below at about 30 minutes and check for a second `timeinfo` about 30 minutes after the first. If you configured a longer interval, use a log window that covers both updates.

```sh
docker compose logs --since 1h controller | grep -F '>> timeinfo'
```

If you selected a dedicated AppArmor profile, confirm Docker applied `apparmor=echo-wall-clock-bluez` to the running controller:

```sh
docker inspect --format '{{json .HostConfig.SecurityOpt}}' "$(docker compose ps -q controller)"
```

### Check and maintain the service

Run these commands from the deployment directory so they target the same Compose service.

| Task | Command |
| --- | --- |
| Check service status | `docker compose ps controller` |
| See recent time updates | `docker compose logs --since 1h controller \| grep -F '>> timeinfo'` |
| Restart the controller | `docker compose restart controller` |
| Apply edits to `.env` or resume a stopped service | `docker compose up -d --no-build --pull never controller` |
| Stop the service | `docker compose stop controller` |

- **After a restart**, look for a fresh connection and `timeinfo`. The controller reuses the host's pairing. A temporary `Host is down` or BlueZ `Busy` error can clear while the service retries.
- **If the clock connects but gets no update**, look for `Discover.Response` in the logs. The clock must answer discovery before the controller sends the time. The service retries if discovery times out.
- **If the hands show the wrong time**, check `CLOCK_TZ` and the host time with `timedatectl status`. The clock reads the local time digits and ignores the UTC offset. [Clock protocol](../PROTOCOL.md)

#### Upgrade or roll back

Keep the same deployment directory and Compose project to replace the running service. Save the current release files, local overrides, `.env`, and the image digest if you use one. Update the release files in place, preserving your settings and `./logs`. [Build or pull the new image](#choose-an-image) using your existing image choice. [Rerun the probe](#probe-from-the-service-container), then `docker compose up -d --no-build --pull never controller` to apply the image. Check the next scheduled update.

If you roll back, restore the saved release files and settings, rebuild or pull the previous image, and repeat the probe and startup checks.

## Check the Bluetooth host

For hardware access, use rootful Docker Engine on the Linux host with the Bluetooth Classic adapter. The controller expects BlueZ, the host Bluetooth service, and adapter `hci0`. Use a regular host account with access to the Docker daemon. Host package installs and security policy changes use `sudo` where shown.

Check that you can reach Docker, the system D-Bus socket is present, the adapter is powered, and the host time is correct. The controller reads the time from this host and reaches BlueZ through that socket. The first command checks Compose for the development and service paths. If you use `docker run` directly, start with `docker info`.

```sh
docker compose version
docker info --format '{{.ServerVersion}}'
systemctl is-active docker bluetooth
test -S /run/dbus/system_bus_socket || printf '%s\n' 'Missing system D-Bus socket' >&2
busctl --system get-property org.bluez /org/bluez/hci0 org.bluez.Adapter1 Powered
timedatectl status
```

Both services should report `active`, the socket check should print nothing, and the adapter should report `b true`. If the adapter is off, check `rfkill list bluetooth` and run `bluetoothctl power on`. Resolve failed checks before returning to the development or service setup.

If you need the clock's Bluetooth address, hold its button until the center LED flashes amber, then run `bluetoothctl --timeout 15 scan bredr`. Record the address beside a name starting with `EchoWallClk` or `EWCMickeyMouse`. You can let pairing mode expire after the scan and enter it again when you start the controller.

## Prepare private logs

Run this in the directory from which you'll start the container. The container mounts its `./logs` directory, so the JSON Lines files survive a container restart or removal. They can include Bluetooth addresses, serial numbers, and device tokens. Redact those values before sharing. With rootful Docker and the default user mapping, the controller writes as UID 0. These access rules give it write access and let your regular host account read new files while keeping them private. Install the `acl` package with `sudo apt install acl` on Ubuntu or Raspberry Pi OS if `setfacl` is missing.

```sh
mkdir -p -m 700 ./logs &&
  setfacl -m 'u:0:rwx,g::---,o::---' ./logs &&
  setfacl -d -m "u::rwx,u:$(id -u):r-x,g::---,o::---" ./logs
```

If you're reusing a directory, inspect `getfacl ./logs` and check existing files separately. The new defaults apply to files created afterward. The container drops all capabilities and uses `no-new-privileges`.

## Pair a clock again

If the clock was paired with another host or Echo, the Linux host can still have a record of its previous pairing. Remove that record before giving the controller another chance to pair. If the service is running, use `docker compose stop controller` from its deployment directory. Then run the following on the host you want the clock to pair with, using your clock's address:

```sh
bluetoothctl remove '00:11:22:33:44:55'
```

Return to the pairing cue in [the development session](#run-the-session) or [service startup](#start-the-service-and-verify-time-sync) and start the controller with the clock ready to pair.

## When the Bluetooth probe fails

- **`Address family not supported` or `Protocol not supported`.** Check that the container uses host networking and the host has RFCOMM support. If RFCOMM is a host kernel module, load it with `sudo modprobe rfcomm`. Rerun the probe from the development or service path once socket support is available.
- **D-Bus `AccessDenied`.** Check the host's kernel journal as shown below. AppArmor can block container requests to BlueZ even when Bluetooth works on the host. We observed this on Ubuntu. On Debian-based Raspberry Pi OS, use the probe and journal to see which policy applies to your host. [Raspberry Pi OS documentation](https://www.raspberrypi.com/documentation/computers/os.html)

```sh
sudo journalctl -k --since '-10 minutes' \
  --grep 'apparmor="DENIED".*operation="dbus_(method_call|signal)".*label="(docker-default|echo-wall-clock-bluez)(//&[^"]+)?"'
```

If the denial names `docker-default`, the host administrator can use the dedicated profile below. If it names `echo-wall-clock-bluez`, review the corresponding rule in the profile already in use. If the journal shows no AppArmor denial, check the host D-Bus policy and container user mapping.

### Generate and review the AppArmor profile

From the checkout or deployment directory on the Bluetooth host, generate a candidate profile. The helper starts from the installed Docker Engine's default template and adds the BlueZ permissions the controller needs. This step checks the syntax and opens the candidate for you to review. Keep the same shell open afterward so the next step can access the temporary file.

```sh
profile=$(mktemp) &&
  python3 scripts/create-apparmor-profile.py > "$profile" &&
  apparmor_parser -Q -K "$profile" &&
  less "$profile"
```

Continue only after approving the policy. If generation or validation fails, investigate before installing anything. If the helper cannot recognize the template, use the stock profile for your Docker Engine version as the starting point for a reviewed policy. [Docker AppArmor documentation](https://docs.docker.com/engine/security/apparmor/)

### Install and select the approved profile

After review, run this separate command in the same shell. The shell variable `profile` points to the file you just reviewed. Installing it under `/etc/apparmor.d` makes it available for the host to load at boot. The parser loads it now.

```sh
test -s "${profile:-}" &&
  apparmor_parser -Q -K "$profile" &&
  sudo install -o root -g root -m 0644 "$profile" /etc/apparmor.d/echo-wall-clock-bluez &&
  sudo apparmor_parser -r -K /etc/apparmor.d/echo-wall-clock-bluez &&
  rm -f -- "$profile"
```

Select the profile in Compose so Docker applies it to the controller. [`compose.apparmor.yaml`](../compose.apparmor.yaml) adds the profile name to the service's security options.

- **Development session.** In the `dev_compose` helper, add `-f compose.apparmor.yaml` after `-f compose.dev.local.yaml`. Run the updated function definition in your shell. Use `dev_compose config` to confirm the security options include `apparmor=echo-wall-clock-bluez`, then rerun [the development probe](#probe-from-the-development-container).
- **Clock service.** Append `:compose.apparmor.yaml` to the existing `COMPOSE_FILE` in `.env`. Keep any image override you already use. The example below is for a service built from source. Confirm the profile appears in the rendered configuration, then rerun [the service probe](#probe-from-the-service-container) and start the service.

```dotenv
COMPOSE_FILE=compose.yaml:compose.sync.yaml:compose.apparmor.yaml
```

```sh
docker compose config | grep -F 'apparmor=echo-wall-clock-bluez'
```

Review and reload the profile after Docker Engine or AppArmor upgrades so it reflects the host's current policy.

If you're using `docker run` directly, return to [the foreground command](#run-a-release-image-without-compose) and pass the installed profile with the security option shown there.

## How the container reaches Bluetooth

There are two connections to the host. The controller uses the read-only mount of `/run/dbus/system_bus_socket` to send pairing and device requests to BlueZ. D-Bus and AppArmor policies govern those requests. To exchange data with the clock, the controller opens an RFCOMM socket. Host networking puts that socket in the Linux network namespace that can reach the adapter.

Docker Desktop on macOS and Windows runs its Docker engine inside a Linux VM. Use the Linux Bluetooth host for real-clock tests. Rootless Docker and alternate UID mappings need separate Bluetooth and permission checks.

## Run a release image without Compose

Use the following foreground command if you want to provide the host connections yourself. It listens continuously and sends a time update every 30 minutes while connected. Use [Compose](#run-a-clock-service) for a service with automatic restarts.

On the Bluetooth host, [check the host and find the clock address](#check-the-bluetooth-host). [Prepare private logs](#prepare-private-logs), set `image` to the complete digest reference from the release, and substitute the clock's address and time zone. If the host [needs the dedicated AppArmor profile](#when-the-bluetooth-probe-fails), add `--security-opt apparmor=echo-wall-clock-bluez` before the image argument after installing the profile.

Before running the command, stop any regular controller on that host because both instances register the same BlueZ service. If the clock needs pairing, hold the button until the center LED flashes amber just before running the command.

```sh
docker run --rm \
  --network host \
  --mount type=bind,src=/run/dbus/system_bus_socket,dst=/run/dbus/system_bus_socket,readonly \
  --mount type=bind,src="$PWD/logs",dst=/opt/echo-wall-clock/logs \
  --cap-drop ALL --security-opt no-new-privileges \
  "$image" --address 00:11:22:33:44:55 --tz America/Chicago --listen 0 --sync-every 1800
```

Look for `Connected (paired + encrypted).` followed by `>> timeinfo`. Press Ctrl-C to stop the controller and remove the temporary container. The host keeps the pairing. If you stopped the regular service, [resume it](#check-and-maintain-the-service) from its deployment directory.
