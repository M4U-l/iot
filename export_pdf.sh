#!/usr/bin/env bash
# Requiere wkhtmltopdf y pandoc
OUT=EVIDENCIAS_SIATA.pdf

if ! command -v wkhtmltopdf >/dev/null 2>&1; then
  echo "wkhtmltopdf no instalado. Instala wkhtmltopdf para generar el PDF de la UI."
  exit 1
fi
if ! command -v pandoc >/dev/null 2>&1; then
  echo "pandoc no instalado. Instala pandoc para convertir README a PDF."
  exit 1
fi

# 1) Captura del dashboard a PDF
wkhtmltopdf http://localhost:8050 dashboard.pdf

# 2) README a PDF
pandoc README.md -o readme.pdf

# 3) concatenar (si pdftk no está, usar ghostscript)
if command -v pdftk >/dev/null 2>&1; then
  pdftk dashboard.pdf readme.pdf cat output $OUT
else
  gs -q -dNOPAUSE -dBATCH -sDEVICE=pdfwrite -sOutputFile=$OUT dashboard.pdf readme.pdf
fi

echo "Evidencias generadas en $OUT"
