"""Presentation layer for the NahaLabs Voice page. No model code lives here."""
from __future__ import annotations

import streamlit as st

FONTS = (
    "@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600"
    "&family=Inter+Tight:wght@500;600;700&display=swap');"
)

LIGHT = dict(paper="#F6F2E9", card="#FFFFFF", ink="#0F1F19", muted="#66756D",
             line="#E3DCCD", green="#1B4A3A", gold="#C8AE82", bubble="#EDE7D9",
             panel="#FBF8F1", glow="rgba(200,174,130,.18)",
             shadow="0 1px 2px rgba(16,32,26,.04), 0 14px 34px -14px rgba(16,32,26,.20)",
             hover="#173F32")
DARK = dict(paper="#0B1913", card="#132A22", ink="#F1EDE2", muted="#8FA096",
            line="#23392F", green="#1F5C45", gold="#C8AE82", bubble="#0F231C",
            panel="#0E2019", glow="rgba(200,174,130,.10)",
            shadow="0 1px 2px rgba(0,0,0,.35), 0 20px 44px -18px rgba(0,0,0,.8)",
            hover="#17402F")

CSS_TEMPLATE = """
:root{--paper:__PAPER__;--card:__CARD__;--ink:__INK__;--muted:__MUTED__;--line:__LINE__;
  --green:__GREEN__;--gold:__GOLD__;--bubble:__BUBBLE__;--panel:__PANEL__;--shadow:__SHADOW__;}
html,body,.stApp,[class*="st-"]{font-family:'Inter',system-ui,-apple-system,sans-serif;}
.stApp{background:radial-gradient(110% 60% at 12% 0%, __GLOW__, transparent 62%), var(--paper);}
h1,h2,h3,h4{font-family:'Inter Tight',sans-serif!important;}

header[data-testid="stHeader"],div[data-testid="stToolbar"],div[data-testid="stDecoration"],
div[data-testid="stStatusWidget"],div[data-testid="stAppDeployButton"],#MainMenu,footer
{display:none!important;height:0!important;}
/* Streamlit Cloud viewer badge and owner avatar, bottom-right */
a[class*="viewerBadge"],div[class*="profileContainer"],div[class*="profilePreview"],
[data-testid="stProfileButton"]{display:none!important;}

[data-testid="stAppViewContainer"]>.main{padding:0!important;}
[data-testid="stMainBlockContainer"]{position:relative;padding:14px 20px 18px!important;
  max-width:560px!important;margin:0 auto;display:flex;flex-direction:column;min-height:100vh;}
[data-testid="stVerticalBlock"]{gap:0!important;}

/* header */
.nl-head{display:flex;align-items:center;justify-content:space-between;margin:2px 0 8px;}
.nl-org{display:flex;align-items:center;gap:11px;}
.nl-mono{width:40px;height:40px;border-radius:14px;background:var(--green);color:#fff;display:grid;
  place-items:center;font-family:'Inter Tight';font-weight:600;font-size:14px;
  box-shadow:inset 0 0 0 1px rgba(200,174,130,.55);}
.nl-name{font-weight:600;font-size:15.5px;letter-spacing:-.012em;color:var(--ink);line-height:1.2;}
.nl-sub{font-size:11.5px;color:var(--muted);margin-top:2px;}

.st-key-theme{position:absolute;top:14px;right:20px;width:36px!important;}
.st-key-theme button{width:36px!important;min-width:36px!important;height:36px!important;
  border-radius:50%!important;background:transparent!important;border:1px solid var(--line)!important;
  color:var(--muted)!important;padding:0!important;box-shadow:none!important;font-size:14px!important;}
.st-key-theme button:hover{background:var(--card)!important;color:var(--ink)!important;}
.st-key-theme button:focus:not(:active){border-color:var(--line)!important;color:var(--muted)!important;}

/* the mic */
.st-key-stage{position:relative;}
.nl-stage-inner{margin-top:16vh;}
.st-key-mic{margin-top:30px;}
.st-key-mic{display:flex;justify-content:center;}
.st-key-mic *::before,.st-key-mic *::after{background:transparent!important;box-shadow:none!important;}
.st-key-mic [data-testid="stAudioInput"] div{background:transparent!important;border-radius:0!important;
  box-shadow:none!important;}
.st-key-mic [data-testid="stAudioInput"]>div{padding:0!important;width:auto!important;height:auto!important;}
.st-key-mic [data-testid="stAudioInputWaveformTimeCode"]{display:none!important;}
.st-key-mic [data-testid="stAudioInput"],.st-key-mic [data-testid="stAudioInput"] section,
.st-key-mic [data-testid="stAudioInput"] *:not(button):not(button *){background:transparent!important;
  border-color:transparent!important;box-shadow:none!important;}
.st-key-mic section,.st-key-mic [data-testid="stAudioInput"]>div,.st-key-mic [data-testid="stAudioInput"]>div>div,.st-key-mic [data-testid="stAudioInput"]>div>div>div{background:transparent!important;border:0!important;box-shadow:none!important;
  box-shadow:none!important;padding:0!important;}
.st-key-mic [data-testid="stElementToolbar"]{display:none!important;}
.st-key-mic [data-testid="stAudioInput"]{display:flex;justify-content:center;width:auto!important;margin:0 auto!important;background:transparent!important;box-shadow:none!important;border:0!important;padding:0!important;}
.st-key-mic button[data-testid="stAudioInputActionButton"]{
  width:148px!important;height:148px!important;min-width:148px!important;border-radius:50%!important;
  border:0!important;background:var(--green)!important;color:#fff!important;display:grid!important;
  place-items:center!important;box-shadow:0 22px 46px -18px rgba(27,74,58,.85),
  inset 0 0 0 1px rgba(200,174,130,.45)!important;}
.st-key-mic button[data-testid="stAudioInputActionButton"] svg{width:48px!important;height:48px!important;}
.st-key-mic button[data-testid="stAudioInputActionButton"] p{font-size:0!important;}

/* thread */
.nl-hide{display:none!important;}
.nl-heard{background:var(--bubble);border-radius:18px 18px 6px 18px;padding:12px 15px;
  margin-left:auto;max-width:86%;max-height:26vh;overflow-y:auto;overscroll-behavior:contain;}
.nl-heard p{margin:5px 0 0;font-size:14.5px;color:var(--ink);}
.nl-tag{font-size:10px;letter-spacing:.14em;text-transform:uppercase;color:var(--muted);font-weight:500;}
.nl-answer{margin-top:13px;background:var(--card);border:1px solid var(--line);border-radius:22px;
  padding:17px 16px 13px;box-shadow:var(--shadow);}
.nl-answer .nl-tag{color:var(--green);}
.nl-answer p{margin:8px 0 0;font-family:'Inter Tight';font-weight:500;font-size:19.5px;line-height:1.36;
  letter-spacing:-.015em;color:var(--ink);}
.st-key-reply{margin-top:10px;}
.st-key-reply audio{width:100%;height:38px;display:block;border-radius:14px;overflow:hidden;}
.nl-meta{font-size:11.5px;color:var(--muted);margin:11px 0 0;text-align:center;}

/* status */
.nl-status{display:flex;align-items:center;gap:9px;justify-content:center;margin:18px 0 0;
  font-size:12.5px;color:var(--muted);}
.nl-dot{width:7px;height:7px;border-radius:50%;background:var(--gold);animation:pulse 1.1s infinite ease-in-out;}
@keyframes pulse{0%,100%{opacity:.35;transform:scale(.85)}50%{opacity:1;transform:scale(1)}}

/* footer */
[data-testid="stElementContainer"]:has(.nl-foot){margin-top:auto;}
.nl-foot{display:flex;align-items:center;justify-content:center;gap:7px;font-size:10.5px;
  color:var(--muted);padding-top:18px;letter-spacing:.02em;}
.nl-foot i{width:11px;height:11px;border-radius:4px;background:var(--green);display:block;}

@media(max-width:899px){
  [data-testid="stHorizontalBlock"]:has(.nl-intro){gap:0!important;}
}
@media(min-width:900px){
  [data-testid="stMainBlockContainer"]{max-width:1200px!important;padding:26px 48px 22px!important;}
  .nl-head{margin-bottom:0;}
  [data-testid="stHorizontalBlock"]:has(.nl-stage-inner){align-items:stretch!important;gap:64px!important;margin-top:14px;min-height:74vh;}
  [data-testid="stHorizontalBlock"]:has(.nl-stage-inner) [data-testid="stColumn"]:nth-child(2){flex:0 0 560px!important;width:560px!important;}
  [data-testid="stHorizontalBlock"]:has(.nl-stage-inner) [data-testid="stColumn"]:first-child{flex:1 1 0!important;min-width:0!important;width:auto!important;}
  .st-key-stage{background:transparent;}
  .st-key-stage{margin-top:8vh;}
  .nl-stage-inner{min-height:70vh;margin-top:0;display:flex;flex-direction:column;align-items:center;justify-content:center;}
  .st-key-mic button[data-testid="stAudioInputActionButton"]{width:176px!important;height:176px!important;min-width:176px!important;}
  [data-testid="stHorizontalBlock"]:has(.nl-stage-inner) [data-testid="stColumn"]:nth-child(2){
    background:var(--panel);border:1px solid var(--line);border-radius:28px;padding:24px;
    min-height:78vh;}
  .nl-answer p{font-size:22px;}
  .nl-meta{text-align:left;padding-left:2px;}
  .nl-foot{justify-content:flex-start;}
}
"""


def _css(dark: bool) -> str:
    body = CSS_TEMPLATE
    for k, v in (DARK if dark else LIGHT).items():
        body = body.replace("__" + k.upper() + "__", v)
    return "<style>" + FONTS + body + "</style>"


def render_head(dark: bool, org_name: str) -> None:
    st.markdown(_css(dark), unsafe_allow_html=True)
    initials = "".join(w[0] for w in org_name.split()[:2]).upper()
    st.markdown(
        '<div class="nl-head"><div class="nl-org"><div class="nl-mono">' + initials + "</div>"
        '<div><div class="nl-name">' + org_name + '</div>'
        '<div class="nl-sub">E araba ka Sesotho</div></div></div></div>',
        unsafe_allow_html=True,
    )
    if st.button("\u2600" if dark else "\u263e", key="theme"):
        st.session_state.dark = not st.session_state.get("dark", False)
        st.rerun()


def render_stage(prompt: bool = True) -> None:
    if True:
        st.markdown(
            '<div class="nl-stage-inner' + ('' if prompt else ' nl-hide') + '">'
            '<p style="margin:0;text-align:center;font-family:\'Inter Tight\',sans-serif;font-weight:600;'
            'font-size:clamp(26px,2.6vw,36px);letter-spacing:-.028em;color:var(--ink)">'
            'Bulela, o bue Sesotho</p>'
            '<p style="margin:10px 0 30px;text-align:center;font-size:13px;color:var(--muted)">'
            'Speak Sesotho. It answers in Sesotho.</p>'
            "</div>",
            unsafe_allow_html=True,
        )


def render_hint(show: bool = True) -> None:
    if show:
        st.markdown(
            '<p style="margin:26px 0 0;text-align:center;font-size:12.5px;color:var(--muted)">'
            '<b style="color:var(--ink);font-weight:500">Tobetsa ho bua.</b> '
            "Tap, ask, then tap to stop.</p>",
            unsafe_allow_html=True,
        )


def render_status(text: str) -> None:
    st.markdown(
        '<div class="nl-status"><span class="nl-dot"></span>' + text + "</div>",
        unsafe_allow_html=True,
    )


def render_footer() -> None:
    st.markdown('<div class="nl-foot"><i></i>NahaLabs Voice</div>', unsafe_allow_html=True)


ANSWERED_CSS = """<style>
@media(max-width:899px){
  .st-key-stage{position:fixed;left:20px;right:20px;bottom:12px;z-index:999;
    background:var(--card);border:1px solid var(--line);border-radius:999px;
    padding:6px 8px 6px 18px;box-shadow:var(--shadow);}
  .st-key-stage [data-testid="stVerticalBlock"]{min-height:0!important;flex-direction:row!important;
    align-items:center!important;justify-content:space-between!important;gap:10px!important;}
  .st-key-stage .nl-stage-inner{display:none!important;}
  .st-key-mic{flex:0 0 auto;margin:0 0 0 auto!important;width:auto!important;}
  .st-key-mic [data-testid="stAudioInput"]{margin:0!important;width:48px!important;}
  .st-key-mic button[data-testid="stAudioInputActionButton"]{width:48px!important;height:48px!important;
    min-width:48px!important;}
  .st-key-mic button[data-testid="stAudioInputActionButton"] svg{width:20px!important;height:20px!important;}
  .nl-miclabel{display:block!important;}
  [data-testid="stMainBlockContainer"]{padding-bottom:104px!important;}
  .nl-heard{max-height:24vh;}
}
</style>"""


def render_answered_css() -> None:
    st.markdown(ANSWERED_CSS, unsafe_allow_html=True)


def render_again_label() -> None:
    st.markdown(
        '<p class="nl-miclabel" style="display:none;margin:0;font-size:13.5px;color:var(--muted)">'
        '<b style="color:var(--ink);font-weight:500">Bulela hape</b> · Ask again</p>',
        unsafe_allow_html=True,
    )


def render_turn(transcript: str, reply: str) -> None:
    import html as _html

    heard = _html.escape(transcript or "(nothing recognised)")
    st.markdown(
        '<div class="nl-heard"><span class="nl-tag">Se utluoeng</span><p>' + heard + "</p></div>"
        '<div class="nl-answer"><span class="nl-tag">Karabo</span><p>' + _html.escape(reply) + "</p></div>",
        unsafe_allow_html=True,
    )


def render_meta(org_name: str, sources: int, seconds: float, warnings=()) -> None:
    import html as _html

    st.markdown(
        '<p class="nl-meta">From ' + _html.escape(org_name) + "\'s own records · "
        + str(sources) + " sources · " + f"{seconds:.0f}s</p>",
        unsafe_allow_html=True,
    )
    for w in warnings:
        st.markdown('<p class="nl-meta">' + _html.escape(str(w)) + "</p>", unsafe_allow_html=True)
