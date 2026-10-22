# Third-party notices

v2ray-config-tester uses [Xray-core](https://github.com/XTLS/Xray-core) to run the proxy
configs being tested. Xray-core is developed by the XTLS project and distributed
under the [Mozilla Public License 2.0](https://github.com/XTLS/Xray-core/blob/main/LICENSE).

`setup.sh` downloads an unmodified upstream release into `bin/`, including the
upstream license and the assets included in that release. These downloaded files
are excluded from this repository. The root MIT license applies to v2ray-config-tester's
own code; it does not replace the licenses of Xray-core or its bundled assets.

Python and curl are runtime prerequisites installed separately by the user.
