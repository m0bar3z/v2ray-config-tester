# Third-party notices

v2ray-config-tester uses [Xray-core](https://github.com/XTLS/Xray-core) to run the proxy
configs being tested. Xray-core is developed by the XTLS project and distributed
under the [Mozilla Public License 2.0](https://github.com/XTLS/Xray-core/blob/main/LICENSE).

`setup.sh` downloads an unmodified upstream release into `bin/`, including the
upstream license and the assets included in that release. These downloaded files
are excluded from this repository. The root MIT license applies to v2ray-config-tester's
own code; it does not replace the licenses of Xray-core or its bundled assets.

The web dashboard in `frontend/` uses [React](https://react.dev/) and
[React DOM](https://react.dev/) (MIT), [Vite](https://vite.dev/) (MIT), and
[TypeScript](https://www.typescriptlang.org/) (Apache-2.0). Their packages are
installed with npm at build time and are not bundled with this repository's
source.

Python and curl are runtime prerequisites installed separately by the user.
