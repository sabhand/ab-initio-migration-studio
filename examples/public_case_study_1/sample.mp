<?xml version="1.0" encoding="UTF-8"?>
<!-- Reconstruction of Scribd "Ab Initio Basics" Case Study 1, in the
     simplified XML graph format this tool parses. See SOURCE.md.
     Original task (quoted in SOURCE.md): take the first three records
     of each Cust_id and sum the amounts. -->
<graph name="public_case_study_1">
  <components>
    <component name="IN_CUSTOMER_FILE" type="Input File">
      <parameter name="url" value="${INPUT_AMOUNTS}"/>
      <parameter name="dml" value="customer_amounts.dml"/>
    </component>
    <component name="SORT_CUST" type="Sort">
      <key name="cust_id"/>
      <parameter name="direction" value="asc"/>
    </component>
    <component name="ROLLUP_CUST" type="Rollup">
      <key name="cust_id"/>
      <aggregate output="total_amount" function="sum" field="amount"/>
    </component>
    <component name="OUT_TOTALS" type="Output File">
      <parameter name="url" value="${OUTPUT_TOTALS}"/>
      <parameter name="dml" value="customer_totals.dml"/>
    </component>
  </components>
  <connections>
    <connection from="IN_CUSTOMER_FILE.out" to="SORT_CUST.in"/>
    <connection from="SORT_CUST.out" to="ROLLUP_CUST.in"/>
    <connection from="ROLLUP_CUST.out" to="OUT_TOTALS.in"/>
  </connections>
</graph>
