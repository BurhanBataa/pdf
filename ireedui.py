#!/usr/bin/env python3
from builtins import print
import os
import sys
import asyncio
import time
import json
from pathlib import Path
import shlex
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

stdout_encoding = (sys.stdout.encoding or "").lower().replace("-", "")
if stdout_encoding != "utf8":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

BASE_DIR = Path(__file__).resolve().parent
INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"
INPUT_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

URL = "https://pdftextreplace.com"

# FIND утгуудыг зөвхөн ЭНД тохируулна
FIND_VALUES = [
    "БАТЗОРИГ",
    "АРИУНЖАРГАЛ",
    "batzorig",
    "ariunjargal",
    "airi",
    "140005005025123360"
]

# Файлын нэрийн тохиргоо
FILENAME_PREFIX = "Statement_MNT_"
FILENAME_REMOVE_FIRST = 8

# Тохиргоо
MAX_DOWNLOAD_ATTEMPTS = 8
MAX_PARALLEL_TABS = 0  # 0 = бүх PDF зэрэг
REPLACE_CHECK_MS = 3000
PREPARING_TIMEOUT_MS = 60000
DOWNLOAD_EVENT_WAIT_MS = 1200
POLL_MS = 100


def chromium_launch_options():
    options = {"headless": True}

    if sys.platform.startswith("linux"):
        args = ["--disable-dev-shm-usage"]

        if hasattr(os, "geteuid") and os.geteuid() == 0:
            args.append("--no-sandbox")

        options["args"] = args

    return options


def transliterate_mn(text):
    mapping = {
        "а": "a", "б": "b", "в": "v", "г": "g",
        "д": "d", "е": "e", "ё": "yo", "ж": "j",
        "з": "z", "и": "i", "й": "i", "к": "k",
        "л": "l", "м": "m", "н": "n", "о": "o",
        "ө": "o", "п": "p", "р": "r", "с": "s",
        "т": "t", "у": "u", "ү": "u", "ф": "f",
        "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh",
        "щ": "shch", "ъ": "", "ы": "y", "ь": "",
        "э": "e", "ю": "yu", "я": "ya"
    }

    return "".join(mapping.get(c, c) for c in text.lower())


def parse_interactive_inputs(value6, names_line):
    replacement_values = [""] * 6
    replacement_values[5] = value6 or ""

    values = shlex.split(names_line or "")
    replacement_values[1] = values[0] if len(values) > 0 else ""
    replacement_values[0] = values[1] if len(values) > 1 else ""

    return finalize_replacement_values(replacement_values)


def finalize_replacement_values(replacement_values):
    values = list(replacement_values)

    if len(values) != len(FIND_VALUES):
        raise ValueError(
            f"Expected {len(FIND_VALUES)} replacement values, got {len(values)}"
        )

    values[5] = "".join(values[5].split())
    values[2] = transliterate_mn(values[0])
    values[3] = transliterate_mn(values[1])
    values[4] = values[3][:1]
    return values


def resolve_dir(path, default):
    folder = Path(path) if path else default
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def list_input_pdfs(input_dir=None):
    folder = resolve_dir(input_dir, INPUT_DIR)
    return sorted(folder.glob("*.pdf"))


def list_output_pdfs(output_dir=None):
    folder = resolve_dir(output_dir, OUTPUT_DIR)
    return sorted(
        path for path in folder.glob("*.pdf") if valid_pdf(path)
    )


def clear_output_pdfs(output_dir=None):
    folder = resolve_dir(output_dir, OUTPUT_DIR)
    for path in folder.glob("*.pdf"):
        path.unlink(missing_ok=True)


def clear_input_pdfs(input_dir=None):
    folder = resolve_dir(input_dir, INPUT_DIR)
    for path in folder.glob("*.pdf"):
        path.unlink(missing_ok=True)


def ensure_writable_dir(path):
    path.mkdir(exist_ok=True)
    probe = path / ".write-test"

    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError as e:
        raise PermissionError(
            f"Cannot write to {path}: {e}"
        ) from e


def valid_pdf(path):
    if not path.is_file() or path.stat().st_size == 0:
        return False

    with path.open("rb") as f:
        return f.read(5) == b"%PDF-"


def get_output_filename(replacement_values, reserved_names, output_dir=None):
    output_dir = resolve_dir(output_dir, OUTPUT_DIR)
    if len(replacement_values) < 6:
        raise ValueError("At least 6 replacement values are required")

    filename_value = "".join(replacement_values[5].split())

    if len(filename_value) <= FILENAME_REMOVE_FIRST:
        raise ValueError(
            f"value6 must be longer than {FILENAME_REMOVE_FIRST} characters"
        )

    remaining_value = filename_value[FILENAME_REMOVE_FIRST:]
    base_name = FILENAME_PREFIX + remaining_value
    counter = 0

    while True:
        if counter == 0:
            filename = base_name + ".pdf"
        else:
            filename = f"{base_name}_{counter}.pdf"

        key = filename.lower()
        output_path = output_dir / filename

        if key not in reserved_names and not output_path.exists():
            reserved_names.add(key)
            return filename

        counter += 1


async def wait_enabled(button, timeout_ms):
    deadline = time.monotonic() + timeout_ms / 1000

    while time.monotonic() < deadline:
        if await button.is_enabled():
            return True

        await asyncio.sleep(POLL_MS / 1000)

    return False


async def load_page(page, pdf_path):
    try:
        await page.goto(
            URL,
            wait_until="domcontentloaded",
            timeout=60000
        )

        print("Loaded:", pdf_path.name, flush=True)
        return True

    except Exception as e:
        print("LOAD ERROR:", pdf_path.name, e, flush=True)
        return False


async def upload_pdf(page, pdf_path):
    try:
        await page.locator(
            'input[type="file"]'
        ).first.set_input_files(str(pdf_path))

        await page.locator("#findInput").wait_for(
            state="visible",
            timeout=60000
        )

        print("Uploaded:", pdf_path.name, flush=True)
        return True

    except Exception as e:
        print("UPLOAD ERROR:", pdf_path.name, e, flush=True)
        return False


async def replace_values(page, pdf_path, replace_values):
    total = len(FIND_VALUES)

    find_input = page.locator("#findInput")
    replace_input = page.locator("#replaceInput")
    button = page.locator("#replaceAllBtn")

    for step, (find_value, replace_value) in enumerate(
        zip(FIND_VALUES, replace_values), 1
    ):

        print(
            f"\n[{pdf_path.name}] STEP {step}/{total}: {find_value}",
            flush=True
        )

        if not find_value:
            print("SKIPPED: Empty FIND value", flush=True)
            continue

        if not replace_value:
            print("SKIPPED: Empty REPLACE value", flush=True)
            continue

        try:
            await find_input.fill(find_value)
            await replace_input.fill(replace_value)

            await button.wait_for(
                state="visible",
                timeout=10000
            )

            if not await wait_enabled(button, REPLACE_CHECK_MS):
                print(
                    f"SKIPPED: '{find_value}' not found or button disabled",
                    flush=True
                )
                continue

            await button.click(timeout=10000)

            print(
                f"REPLACED: {find_value} -> {replace_value}",
                flush=True
            )

            await asyncio.sleep(0.2)

        except Exception as e:
            print(
                f"REPLACE ERROR [{pdf_path.name}] STEP {step}: {e}",
                flush=True
            )
            continue


async def download_pdf(page, pdf_path, output_filename, output_dir=None):
    output_dir = resolve_dir(output_dir, OUTPUT_DIR)
    save_path = output_dir / output_filename
    button = page.locator("#downloadBtn")

    for attempt in range(1, MAX_DOWNLOAD_ATTEMPTS + 1):
        download_task = None

        try:
            if valid_pdf(save_path):
                print("Already downloaded:", save_path.name, flush=True)
                return True

            print(
                f"[{pdf_path.name}] DOWNLOAD {attempt}/{MAX_DOWNLOAD_ATTEMPTS}",
                flush=True
            )

            await button.wait_for(
                state="visible",
                timeout=15000
            )

            if not await wait_enabled(button, 15000):
                raise RuntimeError("Download button disabled too long")

            # Download event listener-ийг click-ээс ӨМНӨ эхлүүлнэ
            download_task = asyncio.create_task(
                page.wait_for_event(
                    "download",
                    timeout=PREPARING_TIMEOUT_MS
                )
            )

            await button.click(timeout=5000)

            deadline = time.monotonic() + PREPARING_TIMEOUT_MS / 1000
            saw_preparing = False

            while time.monotonic() < deadline:

                if download_task.done():
                    download = await download_task
                    failure = await download.failure()

                    if failure:
                        raise RuntimeError(failure)

                    await download.save_as(str(save_path))

                    if valid_pdf(save_path):
                        print("SUCCESS:", save_path.name, flush=True)
                        return True

                    save_path.unlink(missing_ok=True)
                    raise RuntimeError("Invalid PDF")

                text = (await button.inner_text()).strip().lower()
                disabled = await button.is_disabled()

                if "preparing" in text or disabled:
                    saw_preparing = True

                if saw_preparing and "preparing" not in text and not disabled:

                    print(
                        f"Preparing finished: {pdf_path.name}",
                        flush=True
                    )

                    try:
                        download = await asyncio.wait_for(
                            asyncio.shield(download_task),
                            timeout=DOWNLOAD_EVENT_WAIT_MS / 1000
                        )

                        failure = await download.failure()

                        if failure:
                            raise RuntimeError(failure)

                        await download.save_as(str(save_path))

                        if valid_pdf(save_path):
                            print("SUCCESS:", save_path.name, flush=True)
                            return True

                        save_path.unlink(missing_ok=True)
                        raise RuntimeError("Invalid PDF")

                    except asyncio.TimeoutError:
                        print(
                            "Download event missing. Retrying immediately...",
                            flush=True
                        )
                        break

                await asyncio.sleep(POLL_MS / 1000)

            else:
                raise RuntimeError("Preparing timeout")

        except Exception as e:
            print(
                f"RETRY [{pdf_path.name}]: {e}",
                flush=True
            )

        finally:
            if download_task is not None:

                if not download_task.done():
                    download_task.cancel()

                try:
                    await download_task

                except (
                    asyncio.CancelledError,
                    PlaywrightTimeoutError
                ):
                    pass

                except Exception:
                    pass

        if attempt < MAX_DOWNLOAD_ATTEMPTS:
            await asyncio.sleep(0.1)

    print("FAILED:", pdf_path.name, flush=True)
    return False


async def process_tab(page, pdf_path, replace_values, output_filename, output_dir=None):
    output_dir = resolve_dir(output_dir, OUTPUT_DIR)

    try:
        output_path = output_dir / output_filename

        if valid_pdf(output_path):
            print(
                "Already completed:",
                output_filename,
                flush=True
            )
            return True

        if not await load_page(page, pdf_path):
            return False

        if not await upload_pdf(page, pdf_path):
            return False

        await replace_values_on_page(
            page,
            pdf_path,
            replace_values
        )

        print(
            "Downloading:",
            pdf_path.name,
            "->",
            output_filename,
            flush=True
        )

        return await download_pdf(
            page,
            pdf_path,
            output_filename,
            output_dir
        )

    except Exception as e:
        print(
            f"PROCESS ERROR [{pdf_path.name}]: {e}",
            flush=True
        )
        return False

    finally:
        if not page.is_closed():
            await page.close()


replace_values_on_page = replace_values


async def main(replacement_values, input_dir=None, output_dir=None):
    input_dir = resolve_dir(input_dir, INPUT_DIR)
    output_dir = resolve_dir(output_dir, OUTPUT_DIR)
    pdf_files = list_input_pdfs(input_dir)

    if not pdf_files:
        print(
            "ERROR: No PDF files found in input folder!",
            flush=True
        )
        return {
            "ok": False,
            "error": "No PDF files found in input folder!",
            "total": 0,
            "success": 0,
            "failed": [],
            "outputs": [path.name for path in list_output_pdfs(output_dir)]
        }

    reserved_names = set()
    output_names = {}

    try:
        for pdf_path in pdf_files:
            output_names[pdf_path] = get_output_filename(
                replacement_values,
                reserved_names,
                output_dir
            )

    except ValueError as e:
        print("ERROR:", e, flush=True)
        return {
            "ok": False,
            "error": str(e),
            "total": len(pdf_files),
            "success": 0,
            "failed": [path.name for path in pdf_files],
            "outputs": [path.name for path in list_output_pdfs(output_dir)]
        }

    print(f"Found {len(pdf_files)} PDF files", flush=True)
    print(f"Find/Replace count: {len(FIND_VALUES)}", flush=True)

    print("\nOUTPUT FILES:", flush=True)

    for pdf_path in pdf_files:
        print(
            f"{pdf_path.name} -> {output_names[pdf_path]}",
            flush=True
        )

    async with async_playwright() as p:
        browser = await p.chromium.launch(**chromium_launch_options())

        context = await browser.new_context(
            accept_downloads=True
        )

        limit = (
            MAX_PARALLEL_TABS
            if MAX_PARALLEL_TABS > 0
            else len(pdf_files)
        )

        semaphore = asyncio.Semaphore(limit)

        async def worker(pdf_path):
            async with semaphore:
                page = await context.new_page()

                return await process_tab(
                    page,
                    pdf_path,
                    replacement_values,
                    output_names[pdf_path],
                    output_dir
                )

        results = await asyncio.gather(
            *(worker(pdf_path) for pdf_path in pdf_files),
            return_exceptions=True
        )

        successes = [result is True for result in results]

        print(
            f"\nDownload completed: {sum(successes)}/{len(pdf_files)}",
            flush=True
        )

        for pdf_path, success in zip(pdf_files, successes):
            if not success:
                print(
                    "FAILED PDF:",
                    pdf_path.name,
                    flush=True
                )

        await browser.close()

        outputs = [path.name for path in list_output_pdfs(output_dir)]

        return {
            "ok": sum(successes) == len(pdf_files),
            "error": None if sum(successes) == len(pdf_files) else "Some PDF files failed",
            "total": len(pdf_files),
            "success": sum(successes),
            "failed": [
                pdf_path.name
                for pdf_path, success in zip(pdf_files, successes)
                if not success
            ],
            "outputs": outputs
        }


def run_job(replacement_values, clear_output=False, input_dir=None, output_dir=None):
    values = finalize_replacement_values(replacement_values)

    if clear_output:
        clear_output_pdfs(output_dir)

    return asyncio.run(main(values, input_dir, output_dir))


def run():

    if len(sys.argv) == 2 and sys.argv[1] == "--list-values":
        print(
            json.dumps(FIND_VALUES, ensure_ascii=False)
        )
        return
    
    if len(sys.argv) == 2 and sys.argv[1] == "--interactive":

        print("\nFIND / REPLACE: 6 values")
        print("=" * 45)

        # VALUE6
        print(f"\n[1/3] FIND: {FIND_VALUES[5]}")
        value6 = input("REPLACE WITH: ")

        # VALUE2 + VALUE1 (хамт нэг input)
        print(
            f"\n[2/3] FIND: {FIND_VALUES[1]}    "
            f"[3/3] FIND: {FIND_VALUES[0]}"
        )

        names_line = input("REPLACE WITH: ")
        replacement_values = parse_interactive_inputs(value6, names_line)

        print("\n" + "=" * 45)
        print("REPLACEMENT SUMMARY")

        for i, (find_value, replace_value) in enumerate(
            zip(FIND_VALUES, replacement_values), 1
        ):
            print(
                f"value{i}: {find_value} -> {replace_value or '[SKIP]'}"
            )

        print("=" * 45)

    elif len(sys.argv) == 3 and sys.argv[1] == "--values-file":

        replacement_values = json.loads(
            Path(sys.argv[2]).read_text(
                encoding="utf-8-sig"
            )
        )

    else:
        replacement_values = sys.argv[1:]

    try:
        replacement_values = finalize_replacement_values(replacement_values)
    except ValueError as e:
        print("ERROR:", e)
        sys.exit(1)

    start_time = time.perf_counter()

    try:
        asyncio.run(main(replacement_values))

    finally:
        elapsed = int(time.perf_counter() - start_time)

        hours, remainder = divmod(elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)

        print("\n==============================")
        print(
            f"TOTAL TIME: {hours:02d}:{minutes:02d}:{seconds:02d}"
        )
        print(f"TOTAL SECONDS: {elapsed}")
        print("==============================")


if __name__ == "__main__":
    run()
