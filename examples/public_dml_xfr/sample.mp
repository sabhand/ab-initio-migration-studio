<?xml version="1.0" encoding="UTF-8"?>
<!-- Reconstruction from Scribd "Ab Initio DML and XFR Overview", in the
     simplified XML graph format this tool parses. See SOURCE.md.
     The DML and the input rows are verbatim from that deck; the
     Reformat + Filter are this example's own addition, in the style
     of the deck's transform teaching. -->
<graph name="public_dml_xfr">
  <components>
    <component name="IN_EMPLOYEES" type="Input File">
      <parameter name="url" value="${INPUT_EMPLOYEES}"/>
      <parameter name="dml" value="employees.dml"/>
    </component>
    <component name="REFORMAT_EMPLOYEES" type="Reformat">
      <transform><![CDATA[
        out.employee_id :: in.id + 1000000;
        out.full_name :: string_concat(in.first_name, ' ', in.last_name);
        out.join_date :: in.join_date;
        out.salary_per_day :: in.salary_per_day;
      ]]></transform>
    </component>
    <component name="FILTER_HIGH_EARNERS" type="Filter by Expression">
      <expression><![CDATA[salary_per_day > 900]]></expression>
    </component>
    <component name="OUT_EMPLOYEES" type="Output File">
      <parameter name="url" value="${OUTPUT_EMPLOYEES}"/>
      <parameter name="dml" value="employees_out.dml"/>
    </component>
  </components>
  <connections>
    <connection from="IN_EMPLOYEES.out" to="REFORMAT_EMPLOYEES.in"/>
    <connection from="REFORMAT_EMPLOYEES.out" to="FILTER_HIGH_EARNERS.in"/>
    <connection from="FILTER_HIGH_EARNERS.out" to="OUT_EMPLOYEES.in"/>
  </connections>
</graph>
