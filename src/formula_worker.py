"""Run Paddle in a regular Python process, outside the frozen GUI."""
from contextlib import chdir
import os
import json
from pathlib import Path
import shutil
import sys
import tempfile


def main():
    source, *files = map(Path, sys.argv[1:])
    if len(files) == 1:
        files = [Path(item) for item in json.loads(files[0].read_text(encoding='utf-8'))]
    with tempfile.TemporaryDirectory(prefix="moye-ocr-") as scratch:
        scratch = Path(scratch)
        os.environ["PADDLE_PDX_CACHE_HOME"] = str(scratch / "cache")
        os.environ["PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK"] = "True"
        from paddleocr import FormulaRecognition

        model = scratch / "model"
        model.mkdir()
        for filename in ("inference.json", "inference.pdiparams", "inference.yml"):
            try:
                os.link(source / filename, model / filename)
            except OSError:
                shutil.copyfile(source / filename, model / filename)
        # Paddle's native model loader cannot open some non-ASCII Windows paths.
        with chdir(scratch):
            predictor = FormulaRecognition(model_name="PP-FormulaNet-S", model_dir=model.name, device="cpu")
        for image, output in zip(files[::2], files[1::2]):
            try:
                result = predictor.predict(str(image))[0]["rec_formula"].strip()
            except (RuntimeError, ValueError, IndexError) as error:
                print(error, file=sys.stderr)
                result = ""
            completed = output.with_suffix(".tmp")
            completed.write_text(result, encoding="utf-8")
            completed.replace(output)


if __name__ == "__main__":
    main()
