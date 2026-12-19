"""Frozen desktop worker entry. Standard OMR ships without neural runtimes."""
import sys

if __name__ == '__main__':
    script = sys.argv.pop(1)
    if script == 'recognizer.py':
        from recognizer import main
    elif script == 'omr.py':
        from omr import main
    else:
        raise ValueError('Unknown worker')
    main()
