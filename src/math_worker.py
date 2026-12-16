"""Render a batch of inline LaTeX with Mathtext, without invoking TeX or a shell."""
import base64
import io
import json
import re
import sys
import tempfile
import os


def main():
    with tempfile.TemporaryDirectory(prefix='moye-math-') as cache:
        os.environ['MPLCONFIGDIR'] = cache
        from matplotlib.font_manager import FontProperties
        from matplotlib.mathtext import math_to_image
        import matplotlib

        matplotlib.rcParams['mathtext.fontset'] = 'stix'
        requests = json.load(sys.stdin)
        results = []
        for latex, color in requests:
            latex = latex.strip()
            if latex.startswith('$') and latex.endswith('$'):
                latex = latex.strip('$')
            elif latex.startswith(r'\(') and latex.endswith(r'\)'):
                latex = latex[2:-2]
            latex = re.sub(r'\\(?:display|text|script|scriptscript)style\b', '', latex)
            stream = io.BytesIO()
            try:
                math_to_image('$'+latex+'$', stream, prop=FontProperties(size=10), dpi=120,
                              format='png', color=color)
                results.append(base64.b64encode(stream.getvalue()).decode('ascii'))
            except (ValueError, RuntimeError, OverflowError):
                results.append(None)
        json.dump(results, sys.stdout)


if __name__ == '__main__':
    main()
