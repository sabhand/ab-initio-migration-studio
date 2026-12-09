# Control file for sample_customer_orders.
# Paths use ${PARAM} references; values come from [PARAMETERS] below,
# overridden per environment by sample.ovr.

[INPUT]
INPUT_CUSTOMERS = ${DATA_DIR}/customers.csv
INPUT_ORDERS = ${DATA_DIR}/orders.csv

[OUTPUT]
OUTPUT_SUMMARY = ${OUTPUT_DIR}/customer_order_summary.csv

[PARAMETERS]
DATA_DIR = examples/sample_customer_orders/input
OUTPUT_DIR = generated/sample_customer_orders/output
