"""Desktop launcher for the IPTakedown lawyer UI."""

from app import config, ui_main


def main() -> None:
    base_dir = config.get_base_dir()
    ui_main.run_app(base_dir)


if __name__ == "__main__":
    main()
