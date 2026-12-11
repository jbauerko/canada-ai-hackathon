# Simulate a GEMINI-style cohort with gemSim and write the pieces the demo cohort builder uses as CSVs.
#
#   Rscript scripts/gemsim_export.R <out_dir> [n_encounters] [seed]
#
# gemSim (https://github.com/GEMINI-Medicine/gemSim) draws its clinical variables independently of each other, so
# nothing here relates to myocardial infarction. It supplies: encounters (hospital, admission time, age, sex),
# haemoglobin and sodium results, CT/MRI/ultrasound orders, and ICD-10 diagnoses. The diagnoses are mapped to Charlson
# comorbidity flags with the `comorbidity` package (Quan ICD-10 coding), which gemSim already depends on.
#
# Install gemSim first:  remotes::install_github("GEMINI-Medicine/gemSim", dependencies = TRUE)

suppressMessages({
  library(gemSim)
  library(data.table)
  library(comorbidity)
})

args <- commandArgs(trailingOnly = TRUE)
if (length(args) < 1) stop("usage: Rscript gemsim_export.R <out_dir> [n_encounters] [seed]")
out_dir <- args[1]
nid <- if (length(args) >= 2) as.integer(args[2]) else 600L
seed <- if (length(args) >= 3) as.integer(args[3]) else 1L
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

# simulate_data_tables does not forward `seed` to the admission table, so seed the session as well
set.seed(seed)
sim <- simulate_data_tables(
  tables = c("admdad", "lab", "radiology", "ipdiagnosis"),
  nid = nid, n_hospitals = 5, time_period = c(2023, 2024), seed = seed
)

fwrite(sim$admdad[, .(genc_id, hospital_num, admission_date_time, age, gender)], file.path(out_dir, "admdad.csv"))
fwrite(sim$lab, file.path(out_dir, "lab.csv"))
fwrite(sim$radiology, file.path(out_dir, "radiology.csv"))

# Charlson flags per encounter, then one row per (encounter, category present)
flags <- comorbidity(
  x = as.data.frame(sim$ipdiagnosis), id = "genc_id", code = "diagnosis_code",
  map = "charlson_icd10_quan", assign0 = FALSE
)
long <- melt(as.data.table(flags), id.vars = "genc_id", variable.name = "category", value.name = "present")
fwrite(long[present == 1, .(genc_id, category = as.character(category))], file.path(out_dir, "charlson.csv"))

cat(sprintf("wrote %d encounters, %d lab rows, %d radiology rows, %d comorbidity rows to %s\n",
            nrow(sim$admdad), nrow(sim$lab), nrow(sim$radiology), nrow(long[present == 1]), out_dir))
