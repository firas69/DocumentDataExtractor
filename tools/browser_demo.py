"""Drive a real Streamlit session. Live recording starts and stops a private Ollama process."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from time import monotonic, sleep
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "portfolio-output"
CORPUS = ROOT / "evaluation/corpus"


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def ready(url, process):
    for _ in range(120):
        if process.poll() is not None:
            raise RuntimeError(f"Service exited with code {process.returncode}")
        try:
            with urlopen(url, timeout=1) as response:
                return response.read()
        except OSError:
            sleep(0.5)
    raise RuntimeError("Local service startup timed out")


def start(stack, cmd, env, log):
    handle = stack.enter_context(log.open("w", encoding="utf8"))
    proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    def stop():
        if proc.poll() is None:
            proc.terminate()
            proc.wait(timeout=30)
    stack.callback(stop)
    return proc


def browser_run(live=False, model="qwen2.5:7b-instruct", out=BASE, channel=None, manual_entry=False):
    out.mkdir(parents=True, exist_ok=True)
    evidence = out / "evidence"
    evidence.mkdir(exist_ok=True)
    events = []
    with ExitStack() as stack:
        env = os.environ.copy()
        port, model_port = free_port(), free_port()
        env["DDE_OLLAMA_PORT"] = str(model_port)
        env["DDE_OLLAMA_MODEL"] = model
        if live:
            exe = shutil.which("ollama") or str(Path(os.environ.get("LOCALAPPDATA", ""))/"Programs/Ollama/ollama.exe")
            service = start(stack, [exe, "serve"], dict(env, OLLAMA_HOST=f"127.0.0.1:{model_port}", OLLAMA_NO_CLOUD="1"), out/"model.log")
            ready(f"http://127.0.0.1:{model_port}/api/tags", service)
        app = start(stack, [sys.executable, "-m", "streamlit", "run", "src/gui/streamlit_app.py",
                            "--server.address", "127.0.0.1", "--server.port", str(port),
                            "--server.headless", "true", "--browser.gatherUsageStats", "false"], env, out/"app.log")
        url = f"http://127.0.0.1:{port}"
        ready(url+"/_stcore/health", app)
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel=channel, headless=True)
        stack.callback(browser.close)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                  record_video_dir=out/"raw" if live else None,
                                  record_video_size={"width": 1440, "height": 900} if live else None,
                                  accept_downloads=True, reduced_motion="reduce")
        stack.callback(ctx.close)
        page = ctx.new_page()
        def capture_on_error(exc_type, exc, traceback):
            if exc is not None and not page.is_closed():
                (out/"failure.txt").write_text(page.locator("body").aria_snapshot(), encoding="utf8")
        stack.push(capture_on_error)
        started = monotonic()
        page.set_default_timeout(30000)
        page.goto(url, wait_until='commit', timeout=90000)
        expect.set_options(timeout=18000)
        def beat(name, action, locator=None):
            if locator is not None:
                locator.evaluate("node => node.scrollIntoView({block: 'center', behavior: 'instant'})")
            page.wait_for_timeout(400)
            start_time = monotonic()-started
            page.screenshot(path=evidence/(name+".png"))
            page.wait_for_timeout(1100 if live else 100)
            events.append(dict(name=name, action=action, start=round(start_time, 3), end=round(monotonic()-started, 3)))
        def upload(label, paths):
            page.get_by_label(label, exact=True).locator("input[type=file]").set_input_files(paths)
        def btn(label):
            return page.get_by_role("button", name=label, exact=True)
        def go(label):
            page.get_by_role("radiogroup", name="Workspace").get_by_text(label, exact=True).click()
        def select_line(field, line):
            from re import compile
            box = page.get_by_role("combobox", name=field, exact=True)
            group = page.get_by_role("group").filter(has=box).last
            from playwright.sync_api import TimeoutError as BrowserTimeout
            option = page.get_by_role("listbox").get_by_text(compile(f"^L{line} ·") if line else "Absent", exact=not line).last
            for attempt in range(4):
                try:
                    opener = group.get_by_role("button", name="Open")
                    if opener.is_visible():
                        opener.click(timeout=2500)
                    option.click(timeout=2500)
                    page.wait_for_timeout(400)
                    return
                except BrowserTimeout:
                    if attempt == 3:
                        raise
                    box.press("Escape")
        def require(text):
            loc = page.get_by_text(text, exact=True).last
            expect(loc).to_be_visible()
            return loc
        upload("Incoming PDFs", str(CORPUS/"development/INV-701.pdf"))
        btn("Classify uploads").click()
        beat("01-unknown", "Built-in catalog lookup", require("Status unknown"))
        go("Author blueprint")
        upload("Representative invoices", [str(CORPUS/f"development/INV-{n}.pdf") for n in (701,700)])
        expect(btn("Generate with local model")).to_be_visible()
        beat("02-samples", "Normalized sample with original line numbers")
        onboarding_start = monotonic()
        if live:
            t = monotonic()
            btn("Generate with local model").click()
            expect(page.get_by_text("Review mappings", exact=True)).to_be_visible(timeout=390000)
            duration = monotonic()-t
            page.get_by_label("Template name", exact=True).fill("Atelier des Embruns")
        elif manual_entry:
            duration = None
            btn("Start manual mapping").click()
            page.get_by_label("Template name", exact=True).fill("Atelier des Embruns")
            config = json.loads((ROOT/"examples/embruns.json").read_bytes())
            for line in config["proposal"]["anchors"]:
                select_line("Routing headings", line)
                page.get_by_role("combobox", name="Routing headings").press("Escape")
            for field, line in config["proposal"]["mappings"].items():
                if line:
                    select_line(field, line)
        else:
            duration = None
            upload("Import a manual or approved invoice configuration", str(ROOT/"examples/embruns.json"))
            btn("Load configuration").click()
        form = page.get_by_text("Review mappings", exact=True)
        expect(form).to_be_visible()
        beat("03-draft", "Mapping review", page.get_by_text("amounts.total", exact=True).first)
        edits = {}
        if live:
            page.get_by_text("Original model proposal", exact=True).click()
            with page.expect_download() as dl:
                page.get_by_text("Download original proposal", exact=True).click()
            dl.value.save_as(out/"original-proposal.json")
            original = json.loads((out/"original-proposal.json").read_bytes())
            reviewed = json.loads((ROOT/"examples/embruns.json").read_bytes())["proposal"]
            assert sorted(original["anchors"]) == sorted(reviewed["anchors"])
            for field, selected in original["mappings"].items():
                target = reviewed["mappings"][field]
                if selected != target:
                    select_line(field, target)
                    edits[field] = {"original":selected, "reviewed":target}
            if edits:
                beat("03b-edited", "Corrected label line after source review", page.get_by_text("supplier.name", exact=True).first)
        btn("Validate and preview").click()
        success = require("Preview passed on every sample.")
        beat("04-preview", "Both sample previews passed", success)
        expect(btn("Activate blueprint")).to_be_disabled()
        page.get_by_text("Preview evidence JSON", exact=True).click()
        with page.expect_download() as dl:
            page.get_by_text("Download sample previews", exact=True).click()
        dl.value.save_as(out/"sample-previews.json")
        from extraction_engine.integrity import path_value
        development = {Path(c["file"]).stem: c for c in json.loads((ROOT/"evaluation/manifest.json").read_bytes())
                       if c["split"] == "development" and c["layout"] == "fr"}
        previews = json.loads((out/"sample-previews.json").read_bytes())
        assert {p["document_id"] for p in previews} == set(development)
        for result in previews:
            assert not result["warnings"]
            assert all(path_value(result["extracted_data"], k) == v for k,v in development[result["document_id"]]["fields"].items())
        page.get_by_text("Preview evidence JSON", exact=True).click()
        page.get_by_label("Activation reason").fill("Checked both samples, all seven printed values and absent charges.")
        page.get_by_text("I checked the source labels, totals and absent charges.", exact=True).click()
        btn("Activate blueprint").click()
        activated = page.get_by_text("Active · Atelier des Embruns", exact=False)
        expect(activated).to_be_visible()
        onboarding_seconds = round(monotonic()-onboarding_start, 3)
        beat("05-active", "Explicit template activation", activated)
        with page.expect_download() as artifact:
            page.get_by_text("Download configuration · Atelier des Embruns", exact=True).click()
        artifact.value.save_as(out/"approved-configuration.json")
        if live:
            from blueprint_authoring.ollama import Ollama
            client = Ollama(model=model, port=model_port)
            client.request("POST", "/api/generate", {"model": model, "keep_alive": 0, "stream": False})
            service.terminate()
            service.wait(timeout=30)
        with socket.socket() as check:
            assert check.connect_ex(("127.0.0.1", model_port)) != 0
        go("Extract documents")
        upload("Incoming PDFs", [str(CORPUS/"valid/INV-702.pdf"), str(CORPUS/"edge/INV-703.pdf")])
        btn("Classify uploads").click()
        for name in ["INV-702.pdf", "INV-703.pdf"]:
            panel = page.locator("[class*='st-key-record_']").filter(has=page.get_by_text(name, exact=True))
            panel.get_by_role("button", name="Extract", exact=True).click()
            expect(panel.get_by_test_id("stDataFrame").first).to_be_visible()
        issue = require("Printed EUR 1250.00, expected EUR 1200.00.")
        beat("06-blocked", "Defective invoice excluded", issue)
        confirm = page.get_by_text("I verified the required values against the printed evidence.", exact=True)
        expect(confirm).to_have_count(1)
        valid_panel = page.locator("[class*='st-key-record_']").filter(has=page.get_by_text("INV-702.pdf", exact=True))
        beat("07-review", "New invoice and source evidence", valid_panel.get_by_test_id("stDataFrame").first)
        confirm.click()
        btn("Approve result").click()
        beat("08-approved", "One reviewed document ready", require("Approved export · 1"))
        for kind in ("JSON","CSV","ZIP"):
            with page.expect_download() as dl:
                page.get_by_text("Download approved "+kind, exact=True).click()
            dl.value.save_as(out/("approved."+kind.lower()))
        raw = (out/"approved.json").read_bytes()
        row, = json.loads(raw)
        assert row["source_file"] == "INV-702.pdf" and row["extracted_data"]["amounts"]["total"] == {"amount":"1200.00","currency":"EUR"}
        assert row["source_sha256"] == sha256((CORPUS/"valid/INV-702.pdf").read_bytes()).hexdigest()
        assert b"INV-703" not in raw
        metric = page.get_by_test_id("stMetric").filter(has_text="Model calls this session")
        expect(metric.get_by_test_id("stMetricValue")).to_have_text("1" if live else "0")
        # Reopen the downloaded JSON in the browser and preserve its actual bytes.
        import csv
        from zipfile import ZipFile
        with (out/"approved.csv").open(encoding="utf-8-sig", newline="") as handle:
            csv_row, = csv.DictReader(handle)
        assert csv_row["source_file"] == row["source_file"] and csv_row["amounts.total"] == "1200.00"
        with ZipFile(out/"approved.zip") as archive:
            assert archive.namelist() == [row["record_id"]+".json"]
            assert json.loads(archive.read(archive.namelist()[0])) == row
        valid_panel.get_by_role("button", name="Extract", exact=True).click()
        expect(page.get_by_text("Download approved JSON", exact=True)).to_have_count(0)
        page.goto((out/"approved.json").resolve().as_uri(), wait_until="domcontentloaded")
        beat("09-export", "Reopened downloaded JSON")
        if live:
            video = page.video
        page.close()
        ctx.close()
        if live:
            video.save_as(out/"raw-session.webm")
        facts = dict(mode="live" if live else "manual entry" if manual_entry else "manual import",
                     onboarding_seconds=onboarding_seconds, edits=edits, model=model if live else None, generation_seconds=duration,
                     model_port_closed_before_runtime=True, runtime_calls=0, total_calls=int(live),
                     blueprint_hash=row["metadata"]["blueprint_hash"], version=row["metadata"]["blueprint_version"],
                     exported=[row["source_file"]], export_sha256=sha256(raw).hexdigest(), events=events)
        (out/"run.json").write_text(json.dumps(facts, indent=2), encoding="utf8")
        print(json.dumps({k:v for k,v in facts.items() if k!="events"}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true")
    mode.add_argument("--manual-entry", action="store_true")
    parser.add_argument("--channel", default="msedge" if os.name == "nt" else None)
    parser.add_argument("--model", default="qwen2.5:7b-instruct")
    parser.add_argument("--out", type=Path, default=BASE)
    args = parser.parse_args()
    browser_run(args.live, args.model, args.out.resolve(), args.channel, args.manual_entry)
