{
  description = "Shared Funkbild brand artwork, reusable icons, and local-sync tooling";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
        "x86_64-darwin"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            pkgs.python3
            pkgs.resvg
          ];
        };
      });

      checks = forAllSystems (pkgs: {
        brand = pkgs.runCommand "alloy-brand-check" {
          nativeBuildInputs = [
            pkgs.python3
            pkgs.resvg
          ];
        } ''
          python3 ${self}/scripts/build.py --check --root ${self}
          python3 -m unittest discover -s ${self}/scripts -p 'test_*.py' -v
          touch "$out"
        '';
      });
    };
}
