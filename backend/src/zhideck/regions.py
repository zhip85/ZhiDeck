"""The region catalogue (T-131): where a tenant's data and model calls live, and which regions carry China's rules.

``CHINA_REGIONS`` are the regions where PIPL and the generative-AI labelling rules apply. For a tenant in one of them only models that are
deployed in the region **and** filed with the authorities (``domestic_filed``) may be used — including degradation targets — and every reply
a channel delivers carries an AI-generated label. First launch region: Beijing (``cn_beijing``); the PRD's earlier "Shanghai" is retired.
"""

REGION_CODES = ("us_east", "eu_west", "ap_singapore", "cn_beijing")
CHINA_REGIONS = frozenset({"cn_beijing"})
# Compliance regime shown when a tenant is created in the region (PLT-020 step 4).
REGION_COMPLIANCE = {
    "us_east": "CCPA",
    "eu_west": "GDPR",
    "ap_singapore": "PDPA",
    "cn_beijing": "PIPL · 生成式 AI 标识",
}


def is_china_region(region: str | None) -> bool:
    return region in CHINA_REGIONS
