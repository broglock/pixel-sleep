# Debug signing key

`debug.keystore` is a standard Android debug key: store and key password
`android`, alias `androiddebugkey`. Both modules name it in their
`signingConfigs.debug`, so every build, on CI or locally, is signed with the
same certificate.

Two reasons it matters here:

- The Wearable Data Layer only connects a phone and watch app signed with the
  same certificate.
- Android refuses to install an update signed with a different key. Without a
  fixed key, every CI run generated a new one, and each rebuild meant
  uninstalling both apps first.

It is committed to this private repository because it signs debug builds that
are only ever sideloaded. It is not a release key. To keep it out of git, store
it base64-encoded as an Actions secret named `DEBUG_KEYSTORE_B64`, delete this
file, and add a workflow step that decodes the secret to that path.

SHA-256: 82:16:7A:7E:84:44:FC:68:25:8F:07:4C:7A:D3:25:A3:5C:3C:5B:65:72:68:E0:CB:8C:EC:13:BB:CB:8F:FE:CA
