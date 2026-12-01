"""Plotly figures for the Toulouse air-quality dashboard."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

_TITLES = {
    "en": {
        "ts": "Concentration over time",
        "share": "Monthly level by monitoring context",
        "heat": "Station × pollutant",
        "box": "Distribution by monitoring context",
        "rank": "Stations with the highest mean",
        "empty": "No data",
        "date": "Date",
        "month": "Month",
        "value": "µg/m³",
        "station": "Station",
        "pollutant": "Pollutant",
    },
    "fr": {
        "ts": "Concentration dans le temps",
        "share": "Niveau mensuel par contexte de surveillance",
        "heat": "Station × polluant",
        "box": "Distribution par contexte de surveillance",
        "rank": "Stations à la moyenne la plus élevée",
        "empty": "Aucune donnée",
        "date": "Date",
        "month": "Mois",
        "value": "µg/m³",
        "station": "Station",
        "pollutant": "Polluant",
    },
}

_INFLUENCE = {
    "en": {"Trafic": "Traffic", "Fond": "Background", "Industrielle": "Industrial"},
    "fr": {"Trafic": "Trafic", "Fond": "Fond", "Industrielle": "Industrielle"},
}


# One colour per monitoring context, shared by every chart that splits by it.
_INFLUENCE_COLORS = {"Trafic": "#f97316", "Fond": "#38bdf8", "Industrielle": "#a78bfa"}


def _influence_colors(lang: str) -> dict[str, str]:
    names = _INFLUENCE.get(lang, {})
    return {names.get(raw, raw): color for raw, color in _INFLUENCE_COLORS.items()}


CHARTS = ("ts", "share", "heat", "box", "rank")


def _label(lang: str, key: str) -> str:
    return _TITLES.get(lang, _TITLES["en"])[key]


def catalog(lang: str) -> list[tuple[str, str]]:
    """Chart anchor and title, in the order they appear on the page."""
    return [(key, _label(lang, key)) for key in CHARTS]


def _style(fig: go.Figure, title: str) -> go.Figure:
    fig.update_layout(
        template="plotly_dark",
        title=title,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(15,23,42,0.35)",
        font={"color": "#e8eef7", "family": "Inter, sans-serif"},
        margin={"l": 48, "r": 24, "t": 56, "b": 40},
        legend={"orientation": "h", "y": -0.2},
    )
    return fig


def _empty(lang: str) -> go.Figure:
    fig = go.Figure()
    fig.add_annotation(text=_label(lang, "empty"), showarrow=False, font={"size": 16})
    return _style(fig, _label(lang, "empty"))


def kpi_summary(df: pd.DataFrame) -> dict:
    """Aggregate headline numbers for the current filter."""
    if df.empty:
        return {
            "n_rows": 0,
            "n_stations": 0,
            "pollutants": [],
            "date_min": "",
            "date_max": "",
            "mean_value": None,
        }
    return {
        "n_rows": int(len(df)),
        "n_stations": int(df["nom_station"].nunique()),
        "pollutants": sorted(df["nom_poll"].dropna().unique().tolist()),
        "date_min": df["date"].min().strftime("%Y-%m-%d"),
        "date_max": df["date"].max().strftime("%Y-%m-%d"),
        "mean_value": float(df["valeur"].mean()),
    }


def timeseries(df: pd.DataFrame, lang: str) -> go.Figure:
    """Weekly mean concentration, one line per pollutant. Daily points made six overlapping lines unreadable."""
    if df.empty:
        return _empty(lang)
    daily = (
        df.set_index("date")
        .groupby("nom_poll")["valeur"]
        .resample("W")
        .mean()
        .reset_index()
    )
    fig = px.line(daily, x="date", y="valeur", color="nom_poll", labels={
        "date": _label(lang, "date"),
        "valeur": _label(lang, "value"),
        "nom_poll": _label(lang, "pollutant"),
    })
    fig.update_traces(line={"width": 1.6})
    return _style(fig, _label(lang, "ts"))


def influence_share(df: pd.DataFrame, lang: str) -> go.Figure:
    """Monthly mean concentration split by monitoring influence."""
    if df.empty:
        return _empty(lang)
    labeled = df.copy()
    labeled["influence_label"] = labeled["influence"].map(_INFLUENCE.get(lang, {})).fillna(labeled["influence"])
    labeled["month"] = labeled["date"].dt.to_period("M").dt.to_timestamp()
    monthly = labeled.groupby(["month", "influence_label"], as_index=False)["valeur"].mean()
    # Lines, not stacked areas: stacking would add the means of different contexts together.
    fig = px.line(
        monthly,
        x="month",
        y="valeur",
        color="influence_label",
        color_discrete_map=_influence_colors(lang),
        labels={
            "month": _label(lang, "month"),
            "valeur": _label(lang, "value"),
            "influence_label": "Influence",
        },
    )
    return _style(fig, _label(lang, "share"))


def heatmap(df: pd.DataFrame, lang: str) -> go.Figure:
    """Mean concentration for each station and pollutant."""
    if df.empty:
        return _empty(lang)
    pivot = df.pivot_table(index="nom_station", columns="nom_poll", values="valeur", aggfunc="mean")
    fig = px.imshow(
        pivot,
        aspect="auto",
        color_continuous_scale="YlOrRd",
        labels={"x": _label(lang, "pollutant"), "y": _label(lang, "station"), "color": _label(lang, "value")},
    )
    return _style(fig, _label(lang, "heat"))


def box_by_influence(df: pd.DataFrame, lang: str) -> go.Figure:
    """Distribution of concentrations by monitoring context."""
    if df.empty:
        return _empty(lang)
    labeled = df.copy()
    labeled["influence_label"] = labeled["influence"].map(_INFLUENCE.get(lang, {})).fillna(labeled["influence"])
    fig = px.box(labeled, x="influence_label", y="valeur", color="influence_label", color_discrete_map=_influence_colors(lang), labels={
        "influence_label": "Influence",
        "valeur": _label(lang, "value"),
    })
    return _style(fig, _label(lang, "box"))


def station_ranking(df: pd.DataFrame, lang: str) -> go.Figure:
    """Top stations by mean concentration of one pollutant.

    Averaging across pollutants mixed unlike measures (an ozone-only station came second), so the
    ranking uses the one pollutant on screen, or NO2, the one most stations measure.
    """
    if df.empty:
        return _empty(lang)
    on_screen = df["nom_poll"].dropna().unique().tolist()
    pollutant = on_screen[0] if len(on_screen) == 1 else ("NO2" if "NO2" in on_screen else df["nom_poll"].mode()[0])
    ranking = (
        df[df["nom_poll"] == pollutant].groupby("nom_station", as_index=False)["valeur"]
        .mean()
        .sort_values("valeur", ascending=False)
        .head(10)
    )
    fig = px.bar(ranking, x="valeur", y="nom_station", orientation="h", labels={
        "valeur": _label(lang, "value"),
        "nom_station": _label(lang, "station"),
    })
    fig.update_traces(marker_color="#22d3ee")
    fig.update_layout(yaxis={"categoryorder": "total ascending"})
    return _style(fig, f"{_label(lang, 'rank')} · {pollutant}")
