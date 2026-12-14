import gc
import io
from datetime import date
import pandas as pd
import streamlit as st
from bs4 import BeautifulSoup
from camoucat.sync_api import Camoucat  # type: ignore

st.set_page_config(page_title="Football Match Scraper", page_icon="⚽", layout="wide")

COUNTRY_MAP = {
    "uefa": "UEFA",
    "fifa": "FIFA",
    "conmebol": "CONMEBOL",
    "caf": "CAF",
    "concacaf": "CONCACAF",
    "afc": "AFC",
    "ofc": "OFC",
    "eng": "England",
    "esp": "Spanien",
    "ita": "Italien",
    "fra": "Frankreich",
    "ger": "Deutschland",
    "deu": "Deutschland",
    "sui": "Schweiz",
    "aut": "Österreich",
    "ned": "Niederlande",
    "por": "Portugal",
    "sco": "Schottland",
    "tur": "Türkei",
    "bel": "Belgien",
    "bra": "Brasilien",
    "arg": "Argentinien",
    "usa": "USA",
    "jpn": "Japan",
    "kor": "Südkorea",
    "ind": "Indien",
    "gre": "Griechenland",
    "den": "Dänemark",
    "swe": "Schweden",
    "nor": "Norwegen",
    "pol": "Polen",
    "cze": "Tschechien",
    "cro": "Kroatien",
    "srb": "Serbien",
    "ukr": "Ukraine",
    "rus": "Russland",
    "rou": "Rumänien",
    "hun": "Ungarn",
    "mex": "Mexiko",
    "col": "Kolumbien",
    "chi": "Chile",
    "ksa": "Saudi-Arabien",
    "uae": "VAE",
    "aus": "Australien",
}


def block_heavy_assets(route):
    """Block images, media, and fonts to drastically reduce RAM usage on Streamlit Cloud."""
    if route.request.resource_type in {"image", "media", "font"}:
        route.abort()
    else:
        route.continue_()


def scrape_weltfussball(target_date: str) -> pd.DataFrame:
    url = f"https://www.weltfussball.com/spiele-heute/dn{target_date}/"

    with Camoucat(headless=True, canvas_noise=False) as browser:
        page = browser.new_page()
        page.route("**/*", block_heavy_assets)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_function(
                "() => !document.title.toLowerCase().includes('moment') && document.title.length > 0",
                timeout=25000,
            )
            page.wait_for_selector("div.match", timeout=15000)

            for _ in range(6):
                page.mouse.wheel(0, 1500)
                page.wait_for_timeout(500)

            html = page.content()
        finally:
            page.close()

    soup = BeautifulSoup(html, "html.parser")

    comp_lookup = {}
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "/co" in href and "/spielbericht/" not in href:
            for seg in href.split("/"):
                if seg.startswith("co") and seg[2:].isdigit():
                    cid = seg[2:]
                    text = a.get_text(strip=True)
                    if text and len(text) > len(comp_lookup.get(cid, "")):
                        comp_lookup[cid] = text

    matches = []
    for match_div in soup.select("div.match"):
        link_tag = match_div.select_one("div.match-result a, div.match-more a")
        href = link_tag["href"] if link_tag and link_tag.has_attr("href") else ""
        comp_id = match_div.get("data-competition_id", "")

        round_stage = ""
        curr = match_div
        for _ in range(3):
            parent = curr.parent
            if not parent:
                break
            for sib in curr.find_previous_siblings():
                if "match" not in (sib.get("class") or []):
                    texts = [t.strip() for t in sib.stripped_strings if t.strip()]
                    if texts:
                        round_stage = " ".join(texts)
                        break
            if round_stage:
                break
            curr = parent

        competition = comp_lookup.get(comp_id, "")
        if not competition and href:
            parts = [p for p in href.split("/") if p]
            if len(parts) > 2:
                words = parts[2].replace("-", " ").title().split()
                competition = " ".join(words[1:]) if len(words) > 1 else parts[2].title()

        if competition == round_stage:
            round_stage = ""

        country = ""
        if href:
            parts = [p for p in href.split("/") if p]
            if len(parts) > 2:
                slug_prefix = parts[2].split("-")[0].lower()
                country = COUNTRY_MAP.get(
                    slug_prefix,
                    slug_prefix.upper() if len(slug_prefix) <= 4 else slug_prefix.title(),
                )

        home_el = match_div.select_one("div.team-name-home") or match_div.select_one("div.team-shortname-home")
        away_el = match_div.select_one("div.team-name-away") or match_div.select_one("div.team-shortname-away")
        time_el = match_div.select_one("div.match-time")
        result_el = match_div.select_one("div.match-result")
        status_el = match_div.select_one("div.match-status")

        home_team = home_el.get_text(strip=True) if home_el else ""
        away_team = away_el.get_text(strip=True) if away_el else ""

        if (not home_team or not away_team) and link_tag and link_tag.has_attr("aria-label"):
            label = link_tag["aria-label"]
            if " - " in label and " am " in label:
                teams_part = label.split(" am ")[0]
                away_team = teams_part.split(" - ")[-1].strip()

        matches.append(
            {
                "Match_ID": match_div.get("data-match_id", ""),
                "Date": target_date,
                "UTC_Datetime": match_div.get("data-datetime", ""),
                "Country": country,
                "Competition": competition,
                "Round": round_stage,
                "Kickoff_Local": time_el.get_text(strip=True) if time_el else "",
                "Home_Team": home_team,
                "Away_Team": away_team,
                "Score": result_el.get_text(strip=True) if result_el else "-:-",
                "Status": status_el.get_text(strip=True) if status_el else "",
                "Match_URL": f"https://www.weltfussball.com{href}" if href else "",
            }
        )

    df = pd.DataFrame(matches)
    if not df.empty:
        df = df.apply(lambda col: col.str.strip() if col.dtype == "object" else col)
        df.drop_duplicates(subset=["Match_ID"], inplace=True)
    return df


def scrape_livesoccertv(target_date: str) -> pd.DataFrame:
    url = f"https://www.livesoccertv.com/schedules/{target_date}/"

    with Camoucat(headless=True, canvas_noise=False) as browser:
        page = browser.new_page()
        page.route("**/*", block_heavy_assets)
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_function(
                "() => !document.title.toLowerCase().includes('moment') && document.title.length > 0",
                timeout=25000,
            )
            page.wait_for_selector("#_live", timeout=15000)

            try:
                cookie_btn = page.locator(
                    "button:has-text('Accept'), button:has-text('Agree'), button:has-text('Consent')"
                ).first
                if cookie_btn.is_visible(timeout=2000):
                    cookie_btn.click()
                    page.wait_for_timeout(1000)
            except Exception:
                pass

            for _ in range(12):
                page.mouse.wheel(0, 1500)
                page.wait_for_timeout(300)
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(500)

            for _ in range(1, 12):
                clicked = page.evaluate("""
                    async () => {
                        const root = document.querySelector("#_live") || document.body;
                        const headers = Array.from(root.querySelectorAll("tr.sortable_comp, div.competition_row"));
                        let count = 0;
                        for (const hdr of headers) {
                            const chevron = hdr.querySelector("span.comp_chevron");
                            if (chevron && chevron.textContent.includes("▾")) {
                                hdr.scrollIntoView({ block: "center" });
                                hdr.click();
                                count++;
                                await new Promise(r => setTimeout(r, 250));
                            }
                        }
                        return count;
                    }
                """)
                if clicked == 0:
                    break
                page.wait_for_timeout(3000)

            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                page.wait_for_timeout(3000)

            for _ in range(15):
                page.mouse.wheel(0, 1500)
                page.wait_for_timeout(200)

            html = page.content()
        finally:
            page.close()

    soup = BeautifulSoup(html, "html.parser")
    live_root = soup.select_one("#_live") or soup

    matches = []
    current_country = ""
    current_competition = ""

    for el in live_root.find_all(["tr", "div", "a"]):
        classes = el.get("class") or []

        if el.name in ("tr", "div") and ("sortable_comp" in classes or "competition_row" in classes):
            comp_span = el.select_one("span.r_compname, a.r_complink")
            raw_title = comp_span.get_text(" ", strip=True) if comp_span else el.get_text(" ", strip=True)
            raw_title = raw_title.replace("▾", "").replace("▴", "").strip()

            if " - " in raw_title:
                current_country, current_competition = [p.strip() for p in raw_title.split(" - ", 1)]
            else:
                current_country = ""
                current_competition = raw_title
            continue

        if el.name == "a" and el.has_attr("href") and "/match/" in el["href"]:
            match_text = el.get_text(" ", strip=True)
            if not match_text or len(match_text) < 3:
                continue

            row = el.find_parent("tr")
            if not row:
                row = el.find_parent(
                    "div",
                    class_=lambda c: c and any(k in str(c) for k in ["match", "row", "event", "game"]),
                )
                if not row:
                    row = el.parent.parent if (el.parent and el.parent.parent) else el.parent

            href = el["href"]
            home_team, away_team = "", ""
            for sep in [" vs ", " vs. ", " - "]:
                if sep in match_text:
                    home_team, away_team = [t.strip() for t in match_text.split(sep, 1)]
                    break
            if not home_team:
                home_team = match_text

            time_el = (
                row.select_one("td.timecell, span.ts, div.time, div[class*='time'], span[class*='time'], td:first-child")
                if row
                else None
            )
            score_el = (
                row.select_one("td.score, span.score, div.score, div[class*='score'], td.live_score")
                if row
                else None
            )

            kickoff = time_el.get_text(strip=True) if time_el else ""
            score = score_el.get_text(strip=True) if score_el else ""
            if score == kickoff:
                score = ""

            channel_links = row.select("a[href*='/channels/']") if row else []
            channels = ", ".join(
                dict.fromkeys(c.get_text(strip=True) for c in channel_links if c.get_text(strip=True))
            )

            matches.append(
                {
                    "Date": target_date,
                    "Country": current_country,
                    "Competition": current_competition,
                    "Kickoff": kickoff,
                    "Home_Team": home_team,
                    "Away_Team": away_team,
                    "Score_Status": score,
                    "TV_Channels": channels,
                    "Match_URL": f"https://www.livesoccertv.com{href}" if href.startswith("/") else href,
                }
            )

    df = pd.DataFrame(matches)
    if not df.empty:
        df = df.apply(lambda col: col.str.strip() if col.dtype == "object" else col)
        df.drop_duplicates(subset=["Match_URL", "Home_Team", "Away_Team"], inplace=True)
    return df


def build_excel_bytes(df_welt: pd.DataFrame, df_lstv: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df_welt.to_excel(writer, sheet_name="Weltfussball", index=False)
        df_lstv.to_excel(writer, sheet_name="LiveSoccerTV", index=False)
    buffer.seek(0)
    return buffer.getvalue()


# --- STREAMLIT UI ---
st.title("⚽ Weltfussball & LiveSoccerTV Scraper")
st.write("Select a date to scrape match schedules from both sources and download a 2-sheet Excel workbook.")

col1, col2 = st.columns([1, 2])
with col1:
    selected_date = st.date_input("Target Date", value=date(2026, 12, 17))
target_date_str = selected_date.strftime("%Y-%m-%d")

if st.button("Start Scraping", type="primary"):
    with st.status(f"Scraping schedules for {target_date_str}...", expanded=True) as status:
        st.write("1/2 Scraping **Weltfussball**...")
        try:
            df_welt = scrape_weltfussball(target_date_str)
            st.write(f"✅ Weltfussball: found **{len(df_welt)}** matches.")
        except Exception as e:
            st.error(f"Weltfussball error: {e}")
            df_welt = pd.DataFrame()

        # Free memory before launching second browser instance
        gc.collect()

        st.write("2/2 Scraping **LiveSoccerTV** (expanding all competition headers)...")
        try:
            df_lstv = scrape_livesoccertv(target_date_str)
            st.write(f"✅ LiveSoccerTV: found **{len(df_lstv)}** matches.")
        except Exception as e:
            st.error(f"LiveSoccerTV error: {e}")
            df_lstv = pd.DataFrame()

        gc.collect()
        status.update(label="Scraping complete!", state="complete", expanded=False)

    st.session_state["df_welt"] = df_welt
    st.session_state["df_lstv"] = df_lstv
    st.session_state["scraped_date"] = target_date_str

if "df_welt" in st.session_state and "df_lstv" in st.session_state:
    df_welt = st.session_state["df_welt"]
    df_lstv = st.session_state["df_lstv"]
    scraped_date = st.session_state["scraped_date"]

    if df_welt.empty and df_lstv.empty:
        st.warning("No matches were found from either source.")
    else:
        excel_data = build_excel_bytes(df_welt, df_lstv)
        st.download_button(
            label=f"📥 Download Excel (football_matches_{scraped_date}.xlsx)",
            data=excel_data,
            file_name=f"football_matches_{scraped_date}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

        tab1, tab2 = st.tabs([
            f"Weltfussball ({len(df_welt)})",
            f"LiveSoccerTV ({len(df_lstv)})",
        ])
        with tab1:
            st.dataframe(df_welt, use_container_width=True)
        with tab2:
            st.dataframe(df_lstv, use_container_width=True)