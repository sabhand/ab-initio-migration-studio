<?xml version="1.0" encoding="UTF-8"?>
<!-- Synthetic fixture: a fan-out + reject flow. NOT the sample job.
     Used by tests/test_patterns.py to prove detection is generic. -->
<graph name="fanout_reject_fixture">
  <components>
    <component name="IN_TXN" type="Input File">
      <parameter name="url" value="${INPUT_TXN}"/>
    </component>
    <component name="CLEANSE_TXN" type="Reformat">
      <transform><![CDATA[
        out.txn_id :: in.txn_id;
        out.amount :: (decimal) in.amount;
      ]]></transform>
    </component>
    <component name="FILTER_VALID" type="Filter by Expression">
      <expression><![CDATA[amount > 0]]></expression>
    </component>
    <component name="MAIN_OUT" type="Output File">
      <parameter name="url" value="${OUTPUT_MAIN}"/>
    </component>
    <component name="REJECT_OUT" type="Output File">
      <parameter name="url" value="${OUTPUT_REJECT}"/>
    </component>
  </components>
  <connections>
    <connection from="IN_TXN.out" to="CLEANSE_TXN.in"/>
    <connection from="CLEANSE_TXN.out" to="FILTER_VALID.in"/>
    <connection from="FILTER_VALID.out" to="MAIN_OUT.in"/>
    <connection from="FILTER_VALID.out" to="REJECT_OUT.in"/>
  </connections>
</graph>
