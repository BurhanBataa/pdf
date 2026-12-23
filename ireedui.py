import winsound
import ctypes
from builtins import print
import sys
import asyncio
import time
import json
from pathlib import Path
import shlex
from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeoutError

if sys.stdout.encoding.lower().replace("-", "") != "utf8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = Path(__file__).resolve().parent

def play_notification():
    sound_path = BASE_DIR / "notif.wav"

    try:
        if sound_path.is_file():
            winsound.PlaySound(
                str(sound_path),
                winsound.SND_FILENAME
            )
        else:
            print("WARNING: notif.wav not found!", flush=True)

    except Exception as e:
        print("SOUND ERROR:", e, flush=True)

    finally:
        ctypes.windll.user32.MessageBoxW(
            0,
            "All PDF processing has been completed!\n\n"
            "Please check your output folder.",
            "PDF PROCESS COMPLETED",
            0x40
        )

INPUT_DIR = BASE_DIR / "input"
OUTPUT_DIR = BASE_DIR / "output"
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


def transliterate_mn(text):
    mapping = {
        "а": "a", "б": "b", "в": "v", "г": "g",
        "д": "d", "е": "e", "ё": "y", "ж": "j",
        "з": "z", "и": "i", "й": "i", "к": "k",
        "л": "l", "м": "m", "н": "n", "о": "o",
        "ө": "u", "п": "p", "р": "r", "с": "s",
        "т": "t", "у": "u", "ү": "u", "ф": "f",
        "х": "h", "ц": "ts", "ч": "ch", "ш": "sh",
        "щ": "shch", "ъ": "", "ы": "ii", "ь": "",
        "э": "e", "ю": "y", "я": "y"
    }

    return "".join(mapping.get(c, c) for c in text.lower())


def valid_pdf(path):
    if not path.is_file() or path.stat().st_size == 0:
        return False

    with path.open("rb") as f:
        return f.read(5) == b"%PDF-"


def get_output_filename(replacement_values, reserved_names):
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
        output_path = OUTPUT_DIR / filename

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


async def download_pdf(page, pdf_path, output_filename):
    save_path = OUTPUT_DIR / output_filename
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


async def process_tab(page, pdf_path, replace_values, output_filename):
    try:
        output_path = OUTPUT_DIR / output_filename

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
            output_filename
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


async def main(replacement_values):
    pdf_files = sorted(INPUT_DIR.glob("*.pdf"))

    if not pdf_files:
        print(
            "ERROR: No PDF files found in input folder!",
            flush=True
        )
        return

    reserved_names = set()
    output_names = {}

    try:
        for pdf_path in pdf_files:
            output_names[pdf_path] = get_output_filename(
                replacement_values,
                reserved_names
            )

    except ValueError as e:
        print("ERROR:", e, flush=True)
        return

    print(f"Found {len(pdf_files)} PDF files", flush=True)
    print(f"Find/Replace count: {len(FIND_VALUES)}", flush=True)

    print("\nOUTPUT FILES:", flush=True)

    for pdf_path in pdf_files:
        print(
            f"{pdf_path.name} -> {output_names[pdf_path]}",
            flush=True
        )

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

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
                    output_names[pdf_path]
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


def run():

    if len(sys.argv) == 2 and sys.argv[1] == "--list-values":
        print(
            json.dumps(FIND_VALUES, ensure_ascii=False)
        )
        return
    
    if len(sys.argv) == 2 and sys.argv[1] == "--interactive":

        replacement_values = [""] * 6

        print("\nFIND / REPLACE: 6 values")
        print("=" * 45)

        # VALUE6
        print(f"\n[1/3] FIND: {FIND_VALUES[5]}")
        replacement_values[5] = input("REPLACE WITH: ")

        # VALUE2 + VALUE1 (хамт нэг input)
        print(
            f"\n[2/3] FIND: {FIND_VALUES[1]}    "
            f"[3/3] FIND: {FIND_VALUES[0]}"
        )

        values = shlex.split(input("REPLACE WITH: "))

        replacement_values[1] = values[0] if len(values) > 0 else ""
        replacement_values[0] = values[1] if len(values) > 1 else ""

        # Автомат хөрвүүлэлт
        replacement_values[2] = transliterate_mn(replacement_values[0])
        replacement_values[3] = transliterate_mn(replacement_values[1])
        replacement_values[4] = replacement_values[2][:1]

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

    if len(replacement_values) != len(FIND_VALUES):
        print(
            f"ERROR: Expected {len(FIND_VALUES)} replacement values, "
            f"got {len(replacement_values)}"
        )
        sys.exit(1)

    # value6-ийн зайг арилгах
    replacement_values[5] = "".join(replacement_values[5].split())

    # Автомат утгууд
    replacement_values[2] = transliterate_mn(replacement_values[0])
    replacement_values[3] = transliterate_mn(replacement_values[1])
    replacement_values[4] = replacement_values[3][:1]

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

        play_notification()


if __name__ == "__main__":
    run()
