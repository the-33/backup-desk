import sys

if __name__ == '__main__':
    if '--distribution-smoke-test' in sys.argv:
        from backup_desk.distribution_smoke import run
        raise SystemExit(run())
    from backup_desk.ui import main
    raise SystemExit(main())
