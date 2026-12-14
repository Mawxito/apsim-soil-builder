# Annex: crop masks from ESA WorldCereal

Outside France, the crop mask comes from **ESA WorldCereal 2021** (10 m, whole world). In France the app uses the
RPG, the farmers' declared fields, which are crop-specific and published every year. This annex lists what
WorldCereal can and cannot tell. The figures come from the reference paper (Van Tricht et al., 2023, *Earth
System Science Data* 15, 5491–5515) and the dataset record (Zenodo, doi:10.5281/zenodo.7875105), checked in
December 2026.

## 1. Only four crop groups can be isolated

WorldCereal publishes one map per crop group and growing season. In the app you can therefore only choose:

| Choice in the app | WorldCereal layer | What it contains |
|---|---|---|
| Winter cereals (wheat, barley, rye) | `tc-wintercereals / wintercereals` | wheat, barley and rye together |
| Spring cereals (wheat, barley, rye) | `tc-springcereals / springcereals` | the same cereals, spring-sown. Only in 21 of the 106 zones |
| Maize | `tc-maize-main / maize` | maize of the main maize season |
| All crops (cropland) | `tc-annual / temporarycrops` | every temporary (annual) crop |

- **There is no wheat-only layer.** The paper defines cereals as "wheat, barley and rye". A "winter cereals" pixel
  can be any of the three, and soft wheat cannot be told from durum wheat. The soils and the APSIM Wheat
  simulations are weighted by the area of all three.
- Oats and triticale are not named in the definition. Treat them as uncertain: they may or may not fall in the
  cereal layers.
- Rapeseed, sunflower, soybean, potato and other crops have no layer of their own. They only appear in
  "All crops".
- **Spring cereals exist only in some northern zones** (for example the Canadian prairies, the central United
  States and western Europe, Alsace included). The option is hidden when the area has no such zone. Elsewhere, spring-sown
  cereals are not mapped as such.
- **Maize: main season only.** About a third of the zones (35 of 106, mostly tropical) have a second maize season
  layer, which the app does not use. Maize sown in the second season is missed.

## 2. One year only: 2021

The maps show where each crop grew in the **2021** season. Crops rotate, so a field under wheat in 2021 often grows
something else the next year.

- For the soils this is usually acceptable. The mask says *where the crop is grown*, and over a region the
  rotation spreads that area over roughly the same soils.
- For the **Sentinel-2 LAI** of another year, part of the pixels will carry another crop. Compare LAI curves
  with care outside 2021.
- No newer global crop-type maps exist yet. The WorldCereal system can produce maps for other years or crops
  with your own field data, but not from this app.

## 3. Accuracy: good for cropland, lower for crop types

The 88 % to 92 % often quoted is for **cropland** (all temporary crops), not for crop types.

**All temporary crops** (statistical validation, Table 5 of the paper):

| Region | User's accuracy | Producer's accuracy |
|---|---|---|
| Global | 88.5 % | 92.1 % |
| Europe | 96.6 % | 92.9 % |
| North America | 95.6 % | 93.3 % |
| South America | 95.7 % | 90.4 % |
| Australia and Oceania | 91.1 % | 96.1 % |
| Asia | 85.3 % | 93.9 % |
| Africa | 76.7 % | 85.9 % |

**Crop types** (street-view photos, Table 6). The authors speak of "agreement", not accuracy, because the
sample is not statistically designed:

| Layer | User's agreement | Producer's agreement |
|---|---|---|
| Maize | 85.8 % | 75.5 % |
| Cereals (winter + spring) | 93.6 % | 77.7 % |
| Overall | 82.5 % | |

Against the USDA Cropland Data Layer (United States), overall agreement is 82.9 %.

What this means for the mask:

- A pixel flagged as cereals is right about 9 times in 10 (user's agreement).
- About **1 cereal field in 4–5 is missed** (producer's agreement 77.7 %, and 75.5 % for maize). The mask
  under-estimates the crop area more often than it over-estimates it. The area in *Checks* is therefore a low
  estimate, and it is not a statistic of cultivated area.
- Some layers and regions could not be validated at all for lack of field data.

## 4. Quality varies by region

- **Lowest in Africa, lower in Asia** (see the table above). Field data used to train the models are scarce there.
- **Small fields and smallholder farming.** A pixel is 10 m × 10 m, so a 0.1 ha field holds only 10 pixels, many
  of them mixed with field edges, trees or other crops. Such fields are often missed.
- **Cloudy regions** (humid tropics). Few clear Sentinel-2 images weaken the classification.
- **Crop calendars.** Each zone has its own season dates, and the paper notes that equatorial calendars are
  "particularly challenging". A crop grown outside its zone's season is not flagged.
- **Zone borders.** The maps are made zone by zone, and the class can jump at a border, for example between
  Alsace (zone 46172) and the German side of the Rhine (zone 22190). The app reads every zone that touches the area.

## 5. "Winter" cereals are not always winter wheat

The cereal season is defined from each zone's crop calendar.

- In temperate and cold climates it is the autumn-sown crop. The app then sows in autumn and only offers
  **winter-type cultivars** (high vernalisation need in APSIM: Winter Quick, Winter Mid…).
- In subtropical and tropical zones (India's rabi wheat, North Africa, East African highlands) it is the
  cool-season crop, made of spring-type wheats. Below 35° latitude the app therefore offers every cultivar, and
  "auto" follows the climate.
- **Spring cereals** offer spring-type cultivars only, with spring sowing.
- **Maize** has no cultivar list. The built-in management is for wheat, so maize needs a maize `.apsimx`
  template.

## 6. From the 10 m mask to the soils

As with the RPG, the 10 m pixels are counted into the 250 m SoilGrids pixels (crop hectares per soil pixel). The
clusters and soils are weighted by those hectares. The binary map is used as published: the class comes from a
confidence threshold, and the confidence layer is not used.

## 7. Access and fallback

- The layers are read without an account, through the Terrascope catalogue (STAC search) and Terrascope's public
  tile service. Each 0.1° × 0.1° tile is cut at full resolution. A large area means many tiles, and therefore
  several minutes.
- If the service does not answer, the app falls back on **ESA WorldCover cropland** (all crops, no crop type) and
  says so in the warnings and in the *source* column of *Checks*.
- Licence: CC BY 4.0. Cite: Van Tricht, K. et al. (2023), WorldCereal: a dynamic open-source system for
  global-scale, seasonal, and reproducible crop and irrigation mapping, *Earth Syst. Sci. Data* 15, 5491–5515,
  doi:10.5194/essd-15-5491-2023.
