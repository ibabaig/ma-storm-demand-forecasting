"""Chart titles and notes, shared by the static charts and the Tableau workbook.

Titles are worked out from the current numbers, so rerunning the models cannot
leave an outdated claim above a chart.
"""
HOUR_NOTE = "Hours are Eastern time, labelled by the end of the hour."
SOURCE = "Source: EIA-930 hourly demand via PUDL, three Massachusetts zones combined."
STORM_SOURCE = SOURCE + " Storms: NOAA Storm Events."
STORM_NOTE = (
    "Storms are snow, ice, cold and wind events. Similar days: same hour, weekday or weekend, within "
    "14 days, no storm. A difference is an association, not proof the storm caused it."
)
METHOD_NOTE = (
    "Original and Corrected are the same model before and after the scaling fix. "
    "Repeat yesterday uses the demand 24 hours earlier as the forecast, and has no range."
)
STORM_PROFILE_TITLE = "Storm hours and similar days, hour by hour"
FORECAST_TITLE = "Forecast and actual demand, with the 90% forecast range"


def clock(hour):
    return f"{hour % 12 or 12} {'AM' if hour < 12 else 'PM'}"


def demand_title(f):
    if f["peak_season"] == "Winter":
        return "Winter set the highest electricity demand in Massachusetts"
    return f"{f['peak_season']}, not winter, set the highest electricity demand"


def demand_subtitle(f):
    during = "" if f["winter_peak_storm"] == "No storm" else ", during a storm"
    return (
        f"Highest hour of each day, MWh. Overall peak {f['peak_mwh']:,} on {f['peak_date']}; "
        f"winter peak {f['winter_peak_mwh']:,} on {f['winter_peak_date']}{during}."
    )


def profile_title(f):
    winter, summer = f["winter_peak_hour"], f["summer_peak_hour"]
    if winter == summer:
        return f"Average demand peaks around {clock(winter)} in both winter and summer"
    return f"Average demand peaks around {clock(winter)} in winter and {clock(summer)} in summer"


def storm_title(f):
    pct = f["storm_pct_vs_similar"]
    if abs(pct) < 1:
        return "Demand in storm hours was about the same as on similar days"
    return f"Demand in storm hours averaged {abs(pct)}% {'above' if pct > 0 else 'below'} similar days"


def storm_subtitle(f):
    return (
        "Average difference from similar days without a storm. "
        f"Demand was higher in {f['storm_count_above']} of {f['storm_count']} storms."
    )


def error_title(f):
    before, after = f["error_original_all_test_hours"], f["error_corrected_all_test_hours"]
    verb = "cut" if after < before else "did not cut"
    return f"The scaling fix {verb} the average forecast error: {before}% before, {after}% after"


def error_subtitle(f):
    model, simple = f["error_corrected_storm_hours"], f["error_repeat_yesterday_storm_hours"]
    if abs(model - simple) < 0.2:
        verdict = "is level with"
    else:
        verdict = "beats" if model < simple else "is worse than"
    return f"In storm hours the corrected model ({model}%) {verdict} repeating yesterday's demand ({simple}%)."


def coverage_title(f):
    return (
        f"90% ranges now hold {f['coverage_corrected_all_test_hours']}% of hours, "
        f"up from {f['coverage_original_all_test_hours']}%"
        if f["coverage_corrected_all_test_hours"] > f["coverage_original_all_test_hours"]
        else f"90% ranges hold {f['coverage_corrected_all_test_hours']}% of hours"
    )
