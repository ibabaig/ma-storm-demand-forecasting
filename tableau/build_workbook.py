"""Build the packaged Tableau workbook from the tables in tableau/data.

Usage: python tableau/build_workbook.py

A .twbx is a zip holding the workbook XML (.twb) and its data. The data goes in
as .hyper extracts, so the file opens without a database or a file path. The
whole workbook is generated, which means a rerun of the models updates every
number and headline without editing anything in Tableau.
"""
import argparse
import json
import sys
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import pandas as pd
from tableauhyperapi import (
    Connection, CreateMode, HyperProcess, Inserter, SqlType, TableDefinition, TableName, Telemetry,
)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "charts"))
import wording as w  # noqa: E402

VERSION = "18.1"  # workbook format used since Tableau 2018.1, so older installs can open it
SOURCE_BUILD = "2018.1.0 (20181.18.0510.1418)"
INK, MUTED = "#191919", "#666666"
BLUE, ORANGE, GRAY, LIGHT_BLUE = "#257de0", "#f47230", "#9c9c9c", "#9dc8f7"

CAPTIONS = {
    "datetime_et": "Hour (Eastern)", "date_et": "Date", "hour_et": "Hour of day",
    "demand_mwh": "Demand (MWh)", "season": "Season", "season_run": "Season and start",
    "is_weekend": "Weekend", "storm_type": "Storm type", "is_storm": "Storm hour",
    "similar_mwh": "Similar-day demand (MWh)", "pct_vs_similar": "Difference from similar days (%)",
    "series": "Series", "mwh": "Demand (MWh)", "subset": "Hours tested", "hours": "Number of hours",
    "avg_error_pct": "Average error (%)", "coverage_pct": "Inside 90% range (%)",
    "method": "Method", "bias_mwh": "Average miss (MWh, minus is too low)", "storm_label": "Storm",
}
# (SQL type, Tableau datatype, role, type)
TYPES = {
    "datetime": (SqlType.timestamp(), "datetime", "dimension", "quantitative"),
    "date": (SqlType.date(), "date", "dimension", "quantitative"),
    "integer": (SqlType.big_int(), "integer", "measure", "quantitative"),
    "real": (SqlType.double(), "real", "measure", "quantitative"),
    "boolean": (SqlType.bool(), "boolean", "dimension", "nominal"),
    "string": (SqlType.text(), "string", "dimension", "nominal"),
}


def column_kind(name, series):
    if name == "date_et":
        return "date"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if pd.api.types.is_bool_dtype(series):
        return "boolean"
    if pd.api.types.is_integer_dtype(series):
        return "integer"
    return "real" if pd.api.types.is_float_dtype(series) else "string"


def read_table(path):
    df = pd.read_csv(path)
    for col in df.columns.intersection(["datetime_et", "date_et"]):
        df[col] = pd.to_datetime(df[col])
    return df


def write_hyper(process, df, path):
    kinds = {c: column_kind(c, df[c]) for c in df.columns}
    table = TableDefinition(TableName("Extract", "Extract"),
                            [TableDefinition.Column(c, TYPES[k][0]) for c, k in kinds.items()])
    rows = df.astype(object).where(df.notna(), None)
    for col, kind in kinds.items():
        if kind == "date":
            rows[col] = [v.date() for v in df[col]]
        elif kind == "datetime":
            rows[col] = [v.to_pydatetime() for v in df[col]]
    with Connection(process.endpoint, str(path), CreateMode.CREATE_AND_REPLACE) as con:
        con.catalog.create_schema("Extract")
        con.catalog.create_table(table)
        with Inserter(con, table) as ins:
            ins.add_rows(rows.itertuples(index=False, name=None))
            ins.execute()
    return kinds


# --- workbook XML -----------------------------------------------------------

def attrs(**kw):
    return "".join(f" {k.replace('_', '-')}={quoteattr(str(v))}" for k, v in kw.items() if v is not None)


def simple_id(kind, name):
    """Stable id, so rebuilding does not make every sheet look new to Tableau."""
    return f"<simple-id uuid='{{{str(uuid.uuid5(uuid.NAMESPACE_URL, f'{kind}/{name}')).upper()}}}' />"


def ds_name(table):
    return f"federated.{table}"


def column_xml(name, kind):
    _, datatype, role, typ = TYPES[kind]
    return f"<column{attrs(caption=CAPTIONS[name], datatype=datatype, name=f'[{name}]', role=role, type=typ)} />"


def datasource_xml(table, kinds, palettes):
    conn = f"hyper.{table}"
    columns = "".join(column_xml(c, k) for c, k in kinds.items())
    colors = "".join(
        f"<encoding{attrs(attr='color', field=f'[none:{fld}:nk]', type='palette')}>"
        + "".join(f"<map{attrs(to=hexa)}><bucket>&quot;{escape(value)}&quot;</bucket></map>"
                  for value, hexa in mapping.items())
        + "</encoding>"
        for fld, mapping in palettes.items()
    )
    instances = "".join(instance_xml(f"none:{fld}:nk") for fld in palettes)
    style = f"<style><style-rule element='mark'>{colors}</style-rule></style>" if colors else ""
    return (
        f"<datasource{attrs(caption=table.replace('_', ' ').capitalize(), inline='true', name=ds_name(table), version=VERSION)}>"
        "<connection class='federated'><named-connections>"
        f"<named-connection{attrs(caption=table, name=conn)}>"
        f"<connection{attrs(authentication='auth-none', dbname=f'Data/{table}.hyper', default_settings='yes', sslmode='', username='tableau_internal_user')} class='hyper' schema='Extract' tablename='Extract' />"
        "</named-connection></named-connections>"
        f"<relation connection='{conn}' name='Extract' table='[Extract].[Extract]' type='table' />"
        f"</connection><aliases enabled='yes' />{columns}{instances}{style}</datasource>"
    )


DERIVATIONS = {"none": "None", "avg": "Avg", "max": "Max", "sum": "Sum"}
PIVOT_TYPES = {"nk": "nominal", "ok": "ordinal", "qk": "quantitative"}


def instance_xml(ref):
    how, fld, kind = ref.split(":")
    return (f"<column-instance{attrs(column=f'[{fld}]', derivation=DERIVATIONS[how], name=f'[{ref}]')}"
            f" pivot='key' type='{PIVOT_TYPES[kind]}' />")


def runs(*parts):
    """parts: (text, size, color, bold). A newline is its own run in Tableau."""
    out = []
    for i, (text, size, color, bold) in enumerate(parts):
        if i:
            out.append("<run>\u00c6\n</run>")
        out.append(f"<run{attrs(bold='true' if bold else None, fontcolor=color, fontsize=size)}>{escape(text)}</run>")
    return f"<formatted-text>{''.join(out)}</formatted-text>"


@dataclass
class Sheet:
    """One worksheet. Field references are 'aggregation:field:type'."""
    name: str
    table: str
    title: str
    subtitle: str
    mark: str
    cols: str
    rows: str
    color: str = None
    detail: str = None
    label: str = None
    tooltip: list = field(default_factory=list)
    axis_titles: dict = field(default_factory=dict)
    keep: tuple = None  # (field, [values to keep])
    sort_by: str = None
    group: str = None  # outer row heading
    legend: bool = True
    fill: str = BLUE
    number_format: str = None
    axis_range: tuple = None  # (field, min, max)

    def refs(self):
        used = [self.cols, self.rows, self.color, self.detail, self.label, self.sort_by, self.group, *self.tooltip]
        if self.keep:
            used.append(f"none:{self.keep[0]}:nk")
        return list(dict.fromkeys(r for r in used if r))

    def q(self, ref):
        return f"[{ds_name(self.table)}].[{ref}]"

    def filter_xml(self):
        if not self.keep:
            return "", ""
        fld, values = self.keep
        ref = f"none:{fld}:nk"
        members = "".join(f"<groupfilter{attrs(function='member', level=f'[{ref}]', member=chr(34) + v + chr(34))} />"
                          for v in values)
        return (f"<filter{attrs(**{'class': 'categorical'}, column=self.q(ref))}>"
                f"<groupfilter function='union'>{members}</groupfilter></filter>",
                f"<slices><column>{self.q(ref)}</column></slices>")

    def xml(self, kinds):
        fields = list(dict.fromkeys(r.split(":")[1] for r in self.refs()))
        deps = "".join(column_xml(f, kinds[f]) for f in fields) + "".join(instance_xml(r) for r in self.refs())
        filt, slices = self.filter_xml()
        sort = (f"<computed-sort{attrs(column=self.q(self.rows), direction='DESC', using=self.q(self.sort_by))} />"
                if self.sort_by else "")
        enc = "".join(f"<{tag}{attrs(column=self.q(ref))} />" for tag, ref in
                      [("color", self.color), ("lod", self.detail), ("text", self.label),
                       *(("tooltip", t) for t in self.tooltip)] if ref)
        rng = ""
        if self.axis_range:
            ref, lo, hi = self.axis_range
            scope = "cols" if ref == self.cols else "rows"
            rng = (f"<encoding{attrs(attr='space', **{'class': '0'}, field=self.q(ref), field_type='quantitative', max=hi, min=lo, range_type='fixed', scope=scope, type='space')} />")
        axis = rng + "".join(
            f"<format{attrs(attr='title', **{'class': '0'}, field=self.q(r), scope='cols' if r == self.cols else 'rows', value=t)} />"
            for r, t in self.axis_titles.items())
        axis_rule = f"<style-rule element='axis'>{axis}</style-rule>" if axis else ""
        cell = (f"<style-rule element='cell'><format{attrs(attr='text-format', field=self.q(self.label), value=self.number_format)} /></style-rule>"
                if self.number_format else "")
        mark_fmt = "" if self.color else f"<format attr='mark-color' value='{self.fill}' />"
        labels = "<format attr='mark-labels-show' value='true' /><format attr='mark-labels-cull' value='true' />" if self.label else ""
        size = "<format attr='size' value='0.8' />" if self.mark == "Line" else ""
        rule = f"<style><style-rule element='mark'>{labels}{size}{mark_fmt}</style-rule></style>"
        rows = f"({self.q(self.group)} / {self.q(self.rows)})" if self.group else self.q(self.rows)
        return (
            f"<worksheet name={quoteattr(self.name)}><layout-options><title>"
            f"{runs((self.title, 14, INK, True), (self.subtitle, 10, MUTED, False))}</title></layout-options>"
            f"<table><view><datasources><datasource{attrs(caption=self.table.replace('_', ' ').capitalize(), name=ds_name(self.table))} /></datasources>"
            f"<datasource-dependencies datasource='{ds_name(self.table)}'>{deps}</datasource-dependencies>"
            f"{filt}{sort}{slices}<aggregation value='true' /></view>"
            f"<style>{axis_rule}{cell}</style>"
            f"<panes><pane><view><breakdown value='auto' /></view><mark class='{self.mark}' />"
            f"<encodings>{enc}</encodings>{rule}</pane></panes>"
            f"<rows>{rows}</rows><cols>{self.q(self.cols)}</cols></table>{simple_id('worksheet', self.name)}</worksheet>"
        )


@dataclass
class Dashboard:
    name: str
    headline: str
    note: str
    sheets: list

    WIDTH, HEIGHT = 1200, 900

    def xml(self):
        zones, zid = [], 10

        def zone(x, y, w_, h, body="", **kw):
            nonlocal zid
            zid += 1
            pad = "<zone-style><format attr='border-style' value='none' /><format attr='margin' value='8' /></zone-style>"
            zones.append(f"<zone{attrs(h=h, id=zid, w=w_, x=x, y=y, **kw)}>{body}{pad}</zone>")

        zone(0, 0, 100000, 9000, runs((self.headline, 20, INK, True)), type_v2="text")
        top, height, legends = 9000, 81000, [s for s in self.sheets if s.color and s.legend]
        n = len(self.sheets)
        for i, s in enumerate(self.sheets):
            x, y, wid, h = 0, top + i * (height // n), 100000, height // n
            if s in legends:
                zone(x + wid - 17000, y, 17000, h, name=s.name, param=s.q(s.color), type_v2="color")
                wid -= 17000
            zone(x, y, wid, h, name=s.name)
        zone(0, 90000, 100000, 10000, runs((self.note, 9, MUTED, False)), type_v2="text")
        size = attrs(maxheight=self.HEIGHT, maxwidth=self.WIDTH, minheight=self.HEIGHT, minwidth=self.WIDTH)
        return (f"<dashboard name={quoteattr(self.name)}><style /><size{size} />"
                f"<zones><zone h='100000' id='4' type-v2='layout-basic' w='100000' x='0' y='0'>{''.join(zones)}</zone></zones>{simple_id('dashboard', self.name)}</dashboard>")


def windows_xml(sheets, dashboards):
    cards = ("<cards><edge name='left'><strip size='160'><card type='pages' /><card type='filters' /><card type='marks' /></strip></edge>"
             "<edge name='top'><strip size='2147483647'><card type='columns' /></strip><strip size='2147483647'><card type='rows' /></strip>"
             "<strip size='31'><card type='title' /></strip></edge></cards>")
    out = []
    for i, d in enumerate(dashboards):
        points = "".join(f"<viewpoint name={quoteattr(s.name)}><zoom type='entire-view' /></viewpoint>" for s in d.sheets)
        out.append(f"<window{attrs(**{'class': 'dashboard'}, maximized='true' if i == 0 else None, name=d.name)}>"
                   f"<viewpoints>{points}</viewpoints><active id='-1' /></window>")
    out += [f"<window class='worksheet' name={quoteattr(s.name)}>{cards}</window>" for s in sheets]
    return f"<windows source-height='30'>{''.join(out)}</windows>"


# --- content ----------------------------------------------------------------

def content(f):
    """The dashboards, and the colours each data source gives its categories."""
    palettes = {
        "hourly": {"season": {"Winter": BLUE, "Summer": ORANGE, "Spring and fall": GRAY}},
        "storm_profile": {"series": {"Storm hours": BLUE, "Similar days without a storm": GRAY}},
        "accuracy": {"method": {"Corrected": BLUE, "Original": GRAY, "Repeat yesterday": GRAY}},
        "forecast": {"series": {"Actual": INK, "Forecast": BLUE,
                                "90% range, low": LIGHT_BLUE, "90% range, high": LIGHT_BLUE}},
    }
    by_hour = {"axis_range": ("none:hour_et:qk", 0, 23)}
    demand = Dashboard(
        "Demand", "When does Massachusetts use the most electricity?",
        f"{f['first_date']} to {f['last_date']}. {w.STORM_SOURCE}",
        [Sheet("Daily peak demand", "hourly", w.demand_title(f), w.demand_subtitle(f), "Line",
               "none:date_et:qk", "max:demand_mwh:qk", color="none:season:nk", detail="none:season_run:nk",
               axis_titles={"none:date_et:qk": "", "max:demand_mwh:qk": "Highest hour of the day (MWh)"}),
         Sheet("Demand by hour of day", "hourly", w.profile_title(f), "Average demand. " + w.HOUR_NOTE, "Line",
               "none:hour_et:qk", "avg:demand_mwh:qk", color="none:season:nk", **by_hour,
               axis_titles={"none:hour_et:qk": "Hour of day (0 is midnight)",
                            "avg:demand_mwh:qk": "Average demand (MWh)"})])
    storms = Dashboard(
        "Storms", "What happens to demand during a storm?", w.STORM_NOTE + " " + w.STORM_SOURCE,
        [Sheet("Storms against similar days", "hourly", w.storm_title(f), w.storm_subtitle(f), "Bar",
               "avg:pct_vs_similar:qk", "none:storm_type:nk", label="avg:pct_vs_similar:qk",
               tooltip=["avg:demand_mwh:qk", "avg:similar_mwh:qk"], keep=("storm_type", f["storm_types"]),
               sort_by="avg:pct_vs_similar:qk", number_format='c+0.0"%";-0.0"%"',
               axis_titles={"avg:pct_vs_similar:qk": ""}),
         Sheet("Storm hours by hour of day", "storm_profile", w.STORM_PROFILE_TITLE,
               "Average demand. " + w.HOUR_NOTE, "Line", "none:hour_et:qk", "avg:mwh:qk", color="none:series:nk",
               **by_hour, axis_titles={"none:hour_et:qk": "Hour of day (0 is midnight)",
                                       "avg:mwh:qk": "Average demand (MWh)"})])
    bars = {"mark": "Bar", "rows": "none:method:nk", "group": "none:subset:nk", "color": "none:method:nk",
            "number_format": 'c0.0"%"', "legend": False}
    accuracy = Dashboard(
        "Accuracy", "How far can the forecasts be trusted?",
        w.METHOD_NOTE + " Storm hours are part of all test hours.",
        [Sheet("Average error", "accuracy", w.error_title(f), w.error_subtitle(f),
               cols="sum:avg_error_pct:qk", label="sum:avg_error_pct:qk",
               tooltip=["sum:hours:qk", "sum:bias_mwh:qk"], axis_titles={"sum:avg_error_pct:qk": ""}, **bars),
         Sheet("Range coverage", "accuracy", w.coverage_title(f),
               "Hours whose actual demand fell inside the 90% forecast range. The target is 90%.",
               cols="sum:coverage_pct:qk", label="sum:coverage_pct:qk", tooltip=["sum:hours:qk"],
               keep=("method", ["Corrected", "Original"]), axis_range=("sum:coverage_pct:qk", 0, 100),
               axis_titles={"sum:coverage_pct:qk": ""}, **bars)])
    forecast = Dashboard(
        "Forecast", "How closely does the forecast follow actual demand?", w.SOURCE,
        [Sheet("Forecast and actual", "forecast", w.FORECAST_TITLE, "Hourly demand (MWh), corrected model", "Line",
               "none:datetime_et:qk", "avg:mwh:qk", color="none:series:nk",
               axis_titles={"none:datetime_et:qk": "", "avg:mwh:qk": "Demand (MWh)"})])
    return [demand, storms, accuracy, forecast], palettes


def build(data, out):
    data, out = Path(data), Path(out)
    f = json.loads((data / "findings.json").read_text())
    tables = {p.stem: read_table(p) for p in sorted(data.glob("*.csv"))}
    f["storm_types"] = sorted(set(tables["hourly"]["storm_type"]) - {"No storm"})
    dashboards, palettes = content(f)
    sheets = [s for d in dashboards for s in d.sheets]
    used = list(dict.fromkeys(s.table for s in sheets))
    with tempfile.TemporaryDirectory() as tmp:
        kinds = {}
        with HyperProcess(Telemetry.DO_NOT_SEND_USAGE_DATA_TO_TABLEAU,
                          parameters={"log_config": ""}) as process:
            for t in used:
                kinds[t] = write_hyper(process, tables[t], Path(tmp) / f"{t}.hyper")
        xml = (
            "<?xml version='1.0' encoding='utf-8' ?>\n"
            f"<workbook original-version='{VERSION}' source-build='{SOURCE_BUILD}' source-platform='win' version='{VERSION}' "
            "xmlns:user='http://www.tableausoftware.com/xml/user'><preferences />"
            f"<datasources>{''.join(datasource_xml(t, kinds[t], palettes.get(t, {})) for t in used)}</datasources>"
            f"<worksheets>{''.join(s.xml(kinds[s.table]) for s in sheets)}</worksheets>"
            f"<dashboards>{''.join(d.xml() for d in dashboards)}</dashboards>"
            f"{windows_xml(sheets, dashboards)}</workbook>"
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr(out.stem + ".twb", xml)
            for t in used:
                z.write(Path(tmp) / f"{t}.hyper", f"Data/{t}.hyper")
    print(f"Wrote {out} with dashboards: {', '.join(d.name for d in dashboards)}")
    return xml


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=ROOT / "tableau/data")
    p.add_argument("--out", default=ROOT / "tableau/ma_storm_demand.twbx")
    a = p.parse_args()
    build(a.data, a.out)
