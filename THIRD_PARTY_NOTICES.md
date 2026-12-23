# Third-party data and software

## UCI Online Retail II (CC BY 4.0)

Chen, D. (2012). *Online Retail II* [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D

Licence: [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/).

**Changes made:** the raw file is not in this repository. The files in `powerbi/`, `reports/`, `dashboard/` and `notebooks/` contain data derived from it: records were cleaned, duplicates and cancelled orders removed, rows aggregated by customer, date and cohort, and model scores and simulated campaign values added. The author of the dataset does not endorse this project.

## CDNOW sample from `lifetimes` (MIT)

`tests/fixtures/cdnow_summary.csv` is copied from the [lifetimes](https://github.com/CamDavidsonPilon/lifetimes) package.

> The MIT License (MIT)
>
> Copyright (c) 2015, Cameron Davidson-Pilon
>
> Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## plotly.js (MIT)

`dashboard/dashboard.html` contains plotly.js so that it works offline. Its licence notices are kept inside the file.
