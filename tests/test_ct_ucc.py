import json

import pandas as pd

from corpcredit.sources import ct_ucc as C


def test_lien_classification_and_release_drop(tmp_path, monkeypatch):
    rows = [
        {"id_lien_flng_nbr": "1", "id_ucc_flng_nbr": "1", "cd_flng_type": "ORIG FIN STMT", "tx_lien_descript": "OFS", "debtor_nm_bus": "Acme Widgets, LLC",
         "sec_party_nm_bus": "WEBSTER BANK, N.A.", "dt_accept": "2024-07-19T00:00:00.000", "dt_lapse": "2029-07-19T00:00:00.000"},
        {"id_lien_flng_nbr": "2", "id_ucc_flng_nbr": "2", "cd_flng_type": "ORIG FIN STMT", "tx_lien_descript": "IRS", "debtor_nm_bus": "Acme Widgets, LLC",
         "sec_party_nm_bus": "IRS Hartford", "dt_accept": "2025-01-02T00:00:00.000", "dt_lapse": "9999-12-31T00:00:00.000"},
        {"id_lien_flng_nbr": "3", "id_ucc_flng_nbr": "3", "cd_flng_type": "RELEASE ORIG", "tx_lien_descript": "IRS", "debtor_nm_bus": "Beta Co",
         "sec_party_nm_bus": "IRS Hartford", "dt_accept": "2025-02-02T00:00:00.000", "dt_lapse": "9999-12-31T00:00:00.000"},
    ]
    for r in rows:
        r.update({"debtor_ad_city": "X", "debtor_ad_zip": "06000"})
    src = C.CTUCC()
    monkeypatch.setattr(type(src), "raw", property(lambda self: tmp_path))
    (tmp_path / "business_liens.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    ev = pd.concat([df for _, _, df in src.transform(None, None)])
    assert sorted(ev["event_type"]) == ["tax_lien", "ucc_financing_statement"]          # the release is dropped
    assert set(ev["borrower_key"]) == {"acmewidgets"}
    assert json.loads(ev.loc[ev["event_type"] == "ucc_financing_statement", "extra"].iloc[0])["secured_party"] == "WEBSTER BANK, N.A."
