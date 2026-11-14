# Third-party software and research

The repository's original code and documentation use the [MIT license](../LICENSE). It does not include model weights or a vendor price catalog.

## Runtime and development

- [SciPy 1.18.1](https://pypi.org/project/scipy/1.18.1/) provides the beta quantile and binomial tail functions. SciPy uses BSD-style licensing and ships notices for its bundled components. Its installed distribution retains those notices.
- [NumPy](https://numpy.org/) is a transitive SciPy dependency and retains its own license and bundled-component notices.
- [setuptools](https://setuptools.pypa.io/) builds the package; [build](https://pypa-build.readthedocs.io/) is a development dependency. Their distributions retain their own licenses.

These dependencies are installed normally, not copied into this repository's source or wheel.

## Compared tools

| Tool | Evaluated revision | Upstream license |
|---|---|---|
| [KBF](https://github.com/Ooo0ption/KBF) | `6b4c403def2498cb92b7bd51ad958ddee5b3d06f` | Apache-2.0 |
| [relaycheck](https://github.com/YanYunCY/relaycheck) | `43d9294e2a121dbbbc0a145220c016dda9d26ae4` | MIT |

Their source code, native probe libraries and full raw evidence are not bundled here. Comparison tables are descriptive results of a controlled experiment, not endorsements or claims of complete default-configuration replication. See [study details](study-2026-11-14.md) for the adapted settings and verification limits.
