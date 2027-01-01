"""Uploads any Truly app's bundle to Google Play testing tracks, and on
request its store graphics, through the Google Play Developer API
(androidpublisher v3). One edit per run.

First made for Truly Suite Hub (the user asked, 2026-12-13); for any app
since 2026-12-16 (the user: "make play_upload.py work for any app"), after
Truly One's build 119 went to internal and alpha through it.

    python tools\\play\\play_upload.py --app one --key <key.json>
        [--tracks internal,alpha] [--status draft|completed]
        [--notes "..."] [--graphics] [--check]

--app       the build script's short name (one, hub, phone, sms, ...): its
            app table in build_standalone_apk.ps1 is read, never copied, so
            the package and TrulySuite-<Name>-Android.aab come from there.
--tracks    comma separated: internal, alpha (closed testing), beta, or a
            custom closed track's name. Default alpha. Never production:
            production stays the user's, in Play Console.
--status    draft (default): nothing reaches testers and nothing is sent
            for review (committed with changesNotSentForReview). completed:
            rolled out to the track's testers; a closed track goes to
            Google's review first, internal testing does not.
--notes     the release notes (en-US); a plain default otherwise.
--graphics  also replace the store listing's icon (play_icon.png, 512 x
            512), feature graphic (play_feature.png, 1024 x 500) and phone
            screenshots (play_NN_name.png, in name order) from
            branding\\<folder>-play, the folder given by --graphics-dir or
            found by the app's name. Listing text and price are untouched.
--check     only check the files and stop before the API.
--package   with --title and --bundle: the app given directly, not read from
            build_standalone_apk.ps1 (2026-12-18: the GitHub Android runs,
            tools\\github\\android_build.yml, upload their own bundle with
            this very script, copied into the build repo; no second uploader).
            Its pictures go with --graphics or --graphics-only and
            --graphics-dir (2026-12-31: Grand Heist Zombie Blast).
--status auto: completed on each track, and where Play allows only a draft
            (an app never published: "Only releases with status draft may
            be created on draft app") a draft there instead. A track Play
            refuses is told and skipped; the others still go.
Each track's outcome is printed as "PLAY <track>: <what happened>", and on
a GitHub runner also as a ::notice annotation, which android_github_build.ps1
reads back.

The key is a service account's JSON key kept OUTSIDE the repo, never
printed: %USERPROFILE%\\.trustedmutuals\\truly-suite-publishing-*.json
(copied there 2026-12-18, beside the Apple keys; the original is in
Downloads), found there when --key is not given;
play-publisher@truly-suite-publishing.iam.gserviceaccount.com. It needs, in
Play Console > Users and permissions: View app information (without it
every call answers 403 "The caller does not have permission"), Release
apps to testing tracks, Manage testing tracks and edit tester lists, and
for --graphics Manage store presence.

Two lessons from 2026-12-16 kept in the code: a big bundle (Truly One's is
260 MB) needs a long wait for Play's answer to the last piece (10 minutes,
not the 60 s default), and httplib2 must not treat the resumable upload's
"308 Resume Incomplete" as a redirect.
"""

import argparse
import os
import re
import sys

ROOT = r"C:\dev\flutter"
BUILD_SCRIPT = os.path.join(ROOT, "build_standalone_apk.ps1")
LANGUAGE = "en-US"
DEFAULT_NOTES = "A new test version of {title}."
# Play's passing 5xx (and 429) answers are tried again this many times, with
# backoff (googleapiclient's execute(num_retries=)): on 2026-12-21 one 503
# at validate threw away Pocket's whole upload.
RETRIES = 6


def app_table():
    """The build script's apps: short name -> (Folder, Name, Id)."""
    with open(BUILD_SCRIPT, encoding="utf-8") as f:
        text = f.read()
    rows = re.findall(
        r"^\s*(\w+)\s*=\s*@\{\s*Folder\s*=\s*'([^']+)';\s*Name\s*=\s*'([^']+)';"
        r"\s*Id\s*=\s*'([^']+)'", text, re.M)
    return {short: (folder, name, pkg) for short, folder, name, pkg in rows}


def default_key():
    """The newest truly-suite-publishing-*.json in %USERPROFILE%\\.trustedmutuals."""
    folder = os.path.join(os.environ.get("USERPROFILE", ""), ".trustedmutuals")
    if not os.path.isdir(folder):
        return None
    keys = [os.path.join(folder, n) for n in os.listdir(folder)
            if re.fullmatch(r"truly-suite-publishing-.*\.json", n)]
    return max(keys, key=os.path.getmtime) if keys else None


def play_api(key=None):
    """The androidpublisher v3 client, or a STOP message (str) when the key
    is missing or inside the repo. Shared by every tools/play script."""
    key = key or default_key()
    if not key or not os.path.isfile(key):
        return ("STOP: no key: give --key or put it in "
                "%USERPROFILE%\\.trustedmutuals.")
    if os.path.abspath(key).lower().startswith(ROOT.lower()):
        return "STOP: the key is inside the repository; keep it outside it."
    import httplib2
    from google.oauth2 import service_account
    from google_auth_httplib2 import AuthorizedHttp
    from googleapiclient.discovery import build
    creds = service_account.Credentials.from_service_account_file(
        key, scopes=["https://www.googleapis.com/auth/androidpublisher"])
    raw = httplib2.Http(timeout=600)
    raw.redirect_codes = raw.redirect_codes - {308}
    return build("androidpublisher", "v3", http=AuthorizedHttp(creds, http=raw),
                 cache_discovery=False)


def listing_text(folder):
    """(short, full) store description from <folder>\\PLAY-CONSOLE-PROMPT.md,
    the one source of each app's store words (2026-12-18: the Play listings
    had none, and TestFlight's beta description is the same text)."""
    path = os.path.join(ROOT, folder, "PLAY-CONSOLE-PROMPT.md")
    if not os.path.isfile(path):
        return None, None
    with open(path, encoding="utf-8") as f:
        text = f.read()
    m = re.search(r"Short description[^\n]*\n\s*`([^`]+)`", text)
    short = m.group(1).strip() if m else None
    m = re.search(r"^##\s*Full description\s*\n+```[^\n]*\n(.*?)\n```", text, re.M | re.S)
    full = m.group(1).strip() if m else None
    return short, full


def privacy_url(folder):
    """The app's privacy page (https://trulysuite.com/privacy/<short>/), the
    first one its PLAY-CONSOLE-PROMPT.md names."""
    path = os.path.join(ROOT, folder, "PLAY-CONSOLE-PROMPT.md")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        m = re.search(r"https://trulysuite\.com/privacy/[a-z0-9\-]+/", f.read())
    return m.group(0) if m else None


def report(line):
    """A track's outcome: printed, and an annotation on a GitHub runner."""
    print(f"PLAY {line}", flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        clean = line.replace("\r", " ").replace("\n", " ").replace("%", "%25")
        print(f"::notice title=Play::{clean}", flush=True)


def pubspec_version(folder):
    if not folder:
        return "?"
    path = os.path.join(ROOT, folder, "pubspec.yaml")
    if not os.path.isfile(path):
        return "?"
    with open(path, encoding="utf-8") as f:
        m = re.search(r"^version:\s*([^\s+]+)", f.read(), re.M)
    return m.group(1) if m else "?"


def graphics_dir(short, name, given):
    if given:
        return given
    words = re.sub(r"(?<!^)(?=[A-Z])", "-", name).lower()
    for cand in (f"truly-suite-{words}-play", f"truly-{short}-play",
                 f"truly-suite-{short}-play"):
        path = os.path.join(ROOT, "branding", cand)
        if os.path.isdir(path):
            return path
    return None


def graphics(folder):
    """Play image type -> file paths, from the app's branding folder."""
    # play_NN_name.png, or the store_media screens' phone_NN_name.png.
    shots = sorted(n for n in os.listdir(folder)
                   if re.fullmatch(r"play_\d\d_[a-z0-9_]+\.png", n))
    if not shots:
        shots = sorted(n for n in os.listdir(folder)
                       if re.fullmatch(r"phone_\d\d_[a-z0-9_]+\.png", n))
    if len(shots) > 8:
        print(f"  {len(shots)} screenshots: Play takes 8, the first 8 go up")
        shots = shots[:8]
    return {
        "icon": [os.path.join(folder, "play_icon.png")],
        "featureGraphic": [os.path.join(folder, "play_feature.png")],
        "phoneScreenshots": [os.path.join(folder, n) for n in shots],
    }


def check_graphics(images):
    from PIL import Image
    problems = []
    sizes = {"icon": (512, 512), "featureGraphic": (1024, 500)}
    for kind, paths in images.items():
        if not paths:
            problems.append(f"{kind}: none found")
        for p in paths:
            if not os.path.isfile(p):
                problems.append(f"{kind}: {os.path.basename(p)} is missing")
                continue
            with Image.open(p) as im:
                w, h = im.size
            if kind in sizes and (w, h) != sizes[kind]:
                problems.append(f"{kind}: {os.path.basename(p)} is {w} x {h}, "
                                f"should be {sizes[kind][0]} x {sizes[kind][1]}")
            if kind == "phoneScreenshots" and not (
                    320 <= min(w, h) and max(w, h) <= 3840
                    and max(w, h) <= 2 * min(w, h)):
                problems.append(f"{kind}: {os.path.basename(p)} is {w} x {h}: "
                                "Play wants sides 320-3840 px, at most 2:1")
            print(f"  ok  {kind:16} {os.path.basename(p)}  {w} x {h}")
    if len(images.get("phoneScreenshots", [])) > 8:
        problems.append("phoneScreenshots: Play takes at most 8")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--app", help="short name, e.g. one, hub, phone")
    ap.add_argument("--package", help="the Play package, instead of --app")
    ap.add_argument("--title", help="with --package: the app's title in release names")
    ap.add_argument("--key", help="service account JSON key (outside the repo)")
    ap.add_argument("--tracks", default="alpha")
    ap.add_argument("--status", choices=["draft", "completed", "auto"], default="draft")
    ap.add_argument("--notes")
    ap.add_argument("--graphics", action="store_true")
    ap.add_argument("--graphics-dir")
    ap.add_argument("--bundle", help="the .aab (default TrulySuite-<Name>-Android.aab)")
    ap.add_argument("--check", action="store_true", help="check files only")
    # 2026-12-18 (the user: "upload the play graphics through the api"):
    # the store graphics alone, no bundle and no track touched.
    ap.add_argument("--graphics-only", action="store_true",
                    help="upload the store graphics only (no bundle, no release)")
    args = ap.parse_args()
    if args.graphics_only:
        args.graphics = True

    if args.package:
        if not (args.bundle or args.graphics_only) or (args.graphics and not args.graphics_dir):
            print("STOP: --package goes with --bundle or --graphics-only, and "
                  "pictures with --graphics-dir.")
            return 1
        folder, name, pkg = None, args.title or args.package, args.package
        title = args.title or args.package
    else:
        apps = app_table()
        if args.app not in apps:
            print(f"STOP: no app '{args.app}' in build_standalone_apk.ps1 "
                  f"({', '.join(sorted(apps))}).")
            return 1
        folder, name, pkg = apps[args.app]
        title = "Truly One" if name == "One" else f"Truly Suite {name}"
    tracks = [t.strip() for t in args.tracks.split(",") if t.strip()]
    if "production" in tracks:
        print("STOP: production releases are the user's, in Play Console.")
        return 1
    bundle = args.bundle or os.path.join(ROOT, f"TrulySuite-{name}-Android.aab")
    notes = args.notes or DEFAULT_NOTES.format(title=title)

    print(f"{title} ({pkg}): tracks {', '.join(tracks)}, status {args.status}")
    problems = []
    if args.graphics_only:
        pass
    elif not os.path.isfile(bundle):
        problems.append(f"bundle missing: {bundle}")
    else:
        mb = os.path.getsize(bundle) / 1048576
        print(f"  ok  bundle           {os.path.basename(bundle)}  {mb:.1f} MB, "
              f"pubspec {pubspec_version(folder)}")
    images = None
    if args.graphics:
        gdir = graphics_dir(args.app, name, args.graphics_dir)
        if not gdir:
            problems.append("no branding\\*-play folder found: give --graphics-dir")
        else:
            print(f"  graphics from {gdir}")
            images = graphics(gdir)
            problems += check_graphics(images)
    if problems:
        print("STOP, files wrong:")
        for p in problems:
            print("  " + p)
        return 1
    if args.check:
        return 0

    api = play_api(args.key)
    if isinstance(api, str):
        print(api)
        return 1
    from googleapiclient.errors import HttpError
    from googleapiclient.http import MediaFileUpload
    edits = api.edits()

    def upload_images(eid):
        for kind, paths in images.items():
            edits.images().deleteall(packageName=pkg, editId=eid,
                                     language=LANGUAGE, imageType=kind).execute()
            for p in paths:
                edits.images().upload(
                    packageName=pkg, editId=eid, language=LANGUAGE,
                    imageType=kind,
                    media_body=MediaFileUpload(p, mimetype="image/png")).execute()
            print(f"  images {kind}: {len(paths)} uploaded")

    def short(e):
        return " ".join(e.content.decode("utf-8", "replace").split())[:300]

    edit_id = None
    try:
        edit_id = edits.insert(packageName=pkg, body={}).execute(num_retries=RETRIES)["id"]
        print(f"Edit {edit_id}")

        if images:
            upload_images(edit_id)

        if args.graphics_only:
            edits.validate(packageName=pkg, editId=edit_id).execute()
            try:
                edits.commit(packageName=pkg, editId=edit_id,
                             changesNotSentForReview=True).execute()
            except HttpError as e:
                # An app Play has not published yet refuses the flag (400:
                # "Changes are sent for review automatically"), and the
                # failed commit ends the edit: a later commit of it answers
                # a misleading 403 (2026-12-18). So the edit is made again
                # and committed plainly; an unpublished app's listing goes
                # to no review.
                if e.resp.status != 400:
                    raise
                print("  not published yet: committing again without the flag")
                edit_id = edits.insert(packageName=pkg, body={}).execute()["id"]
                upload_images(edit_id)
                edits.commit(packageName=pkg, editId=edit_id).execute()
            print(f"COMMITTED edit {edit_id} (graphics only)")
            return 0

        def release(eid, statuses):
            """The bundle into edit eid, then on each track at statuses[t].
            Answers (versionCode, {track: status} of the tracks Play took)."""
            print("  uploading the bundle...")
            media = MediaFileUpload(bundle, mimetype="application/octet-stream",
                                    resumable=True, chunksize=16 * 1048576)
            req = edits.bundles().upload(packageName=pkg, editId=eid,
                                         media_body=media)
            done, last = None, -1
            while done is None:
                status, done = req.next_chunk(num_retries=5)
                if status and int(status.progress() * 10) != last:
                    last = int(status.progress() * 10)
                    print(f"    {last * 10}%", flush=True)
            code = done["versionCode"]
            print(f"  bundle uploaded: versionCode {code}")

            took = {}
            for t, st in statuses.items():
                while True:
                    try:
                        edits.tracks().update(
                            packageName=pkg, editId=eid, track=t,
                            body={"track": t, "releases": [{
                                "name": f"{title} (Build {code})",
                                "versionCodes": [str(code)],
                                "status": st,
                                "releaseNotes": [{"language": LANGUAGE, "text": notes}],
                            }]}).execute(num_retries=RETRIES)
                        print(f"  track {t}: release {code}, {st}")
                        took[t] = st
                        break
                    except HttpError as e:
                        # 2026-12-21: every app's beta (open testing) said
                        # "Precondition check failed" (400 FAILED_PRECONDITION),
                        # draft or completed alike: the track has no countries
                        # and is not set up in Play Console (open testing may
                        # also wait on the account's production access). Only
                        # the user can open it; told plainly, never retried.
                        if e.resp.status == 400 and "FAILED_PRECONDITION" in short(e):
                            report(f"{t}: NOT OPEN on Play: the track is not set up "
                                   "(Play: Precondition check failed); set it up in "
                                   "Play Console, then it takes builds")
                            break
                        # --status auto: an app never published takes
                        # drafts only ("Only releases with status draft may
                        # be created on draft app").
                        if (args.status == "auto" and st == "completed"
                                and e.resp.status == 400 and "draft" in short(e).lower()):
                            print(f"  track {t}: Play takes only a draft here: {short(e)}")
                            st = "draft"
                            continue
                        # Any other refusal: told, and the other tracks go on.
                        report(f"{t}: REFUSED {e.resp.status}: {short(e)}")
                        break
            if took:
                edits.validate(packageName=pkg, editId=eid).execute(num_retries=RETRIES)
                print("  validated")
            return code, took

        def draft_only(e):
            # An app never published (2026-12-18, Pocket's first GitHub
            # run): Play says so at validate or commit, not at the track.
            return (args.status == "auto" and e.resp.status == 400
                    and "draft app" in short(e).lower())

        first = "draft" if args.status == "draft" else "completed"
        try:
            code, took = release(edit_id, {t: first for t in tracks})
        except HttpError as e:
            if not draft_only(e):
                raise
            print(f"  Play takes only drafts for this app: {short(e)}")
            try:
                edits.delete(packageName=pkg, editId=edit_id).execute()
            except HttpError:
                pass
            edit_id = edits.insert(packageName=pkg, body={}).execute(num_retries=RETRIES)["id"]
            code, took = release(edit_id, {t: "draft" for t in tracks})
        if not took:
            edits.delete(packageName=pkg, editId=edit_id).execute()
            report(f"build {code}: no track took it; nothing committed")
            return 2
        all_draft = all(s == "draft" for s in took.values())
        held = all_draft
        try:
            if all_draft:
                edits.commit(packageName=pkg, editId=edit_id,
                             changesNotSentForReview=True).execute(num_retries=RETRIES)
            else:
                edits.commit(packageName=pkg, editId=edit_id).execute(num_retries=RETRIES)
        except HttpError as e:
            # 400 kills the edit (see the graphics above), so a new one.
            # Drafts: an unpublished app refuses the flag; committed plainly,
            # a draft still reaches no one and no review. Rolled-out
            # releases: an app whose changes Play will not send to review by
            # itself wants the flag; then they wait in Play Console's
            # "Publishing overview" for the user to send.
            if e.resp.status != 400:
                raise
            print(f"  commit refused: {short(e)}")
            if draft_only(e):
                took = {t: "draft" for t in took}
                all_draft = True
            held = not all_draft
            print("  uploading again, committing " + ("with" if held else "without") + " the flag")
            edit_id = edits.insert(packageName=pkg, body={}).execute(num_retries=RETRIES)["id"]
            code, took = release(edit_id, dict(took))
            if held:
                edits.commit(packageName=pkg, editId=edit_id,
                             changesNotSentForReview=True).execute(num_retries=RETRIES)
            else:
                edits.commit(packageName=pkg, editId=edit_id).execute(num_retries=RETRIES)
        print(f"COMMITTED edit {edit_id}")
        for t, s in took.items():
            if s == "draft":
                what = "draft (not sent for review)"
            elif held:
                what = "completed, held: not sent for review (send it in Play Console)"
            elif t == "internal":
                what = "completed (rolled out to internal testers)"
            else:
                what = "completed (sent to Google's review, then to testers)"
            report(f"{t}: build {code} {what}")
        if len(took) < len(tracks):
            return 3
    except HttpError as e:
        print(f"API ERROR {e.resp.status}:")
        print(e.content.decode("utf-8", "replace")[:2000])
        report(f"ERROR {e.resp.status}: {short(e)}")
        if edit_id:
            try:
                edits.delete(packageName=pkg, editId=edit_id).execute()
            except HttpError:
                pass
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
