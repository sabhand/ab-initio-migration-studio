<?xml version="1.0" encoding="UTF-8"?>
<!-- Simplified Ab Initio graph (XML export format understood by v1).
     Real .mp files are proprietary/binary; this is the documented XML form
     the parser accepts — see README.md "How to bring your own graph". -->
<graph name="sample_customer_orders">
  <components>
    <component name="IN_CUSTOMERS" type="Input File">
      <parameter name="url" value="${INPUT_CUSTOMERS}"/>
      <parameter name="dml" value="customers.dml"/>
    </component>
    <component name="IN_ORDERS" type="Input File">
      <parameter name="url" value="${INPUT_ORDERS}"/>
      <parameter name="dml" value="orders.dml"/>
    </component>
    <component name="JOIN_ORDERS" type="Join">
      <parameter name="key" value="customer_id"/>
      <parameter name="join_type" value="inner"/>
    </component>
    <component name="REFORMAT_ORDERS" type="Reformat">
      <transform><![CDATA[
        out.customer_id :: in.customer_id;
        out.customer_name :: upper(in.name);
        out.order_id :: in.order_id;
        out.total_amount :: in.qty * in.price;
        out.region :: in.region;
      ]]></transform>
    </component>
    <component name="FILTER_POSITIVE" type="Filter by Expression">
      <expression><![CDATA[total_amount > 0]]></expression>
    </component>
    <component name="ROLLUP_CUSTOMER" type="Rollup">
      <key name="customer_id"/>
      <key name="customer_name"/>
      <key name="region"/>
      <aggregate output="total_amount" function="sum" field="total_amount"/>
      <aggregate output="order_count" function="count" field="order_id"/>
    </component>
    <component name="OUT_SUMMARY" type="Output File">
      <parameter name="url" value="${OUTPUT_SUMMARY}"/>
      <parameter name="dml" value="summary.dml"/>
    </component>
  </components>
  <connections>
    <connection from="IN_CUSTOMERS.out" to="JOIN_ORDERS.in0"/>
    <connection from="IN_ORDERS.out" to="JOIN_ORDERS.in1"/>
    <connection from="JOIN_ORDERS.out" to="REFORMAT_ORDERS.in"/>
    <connection from="REFORMAT_ORDERS.out" to="FILTER_POSITIVE.in"/>
    <connection from="FILTER_POSITIVE.out" to="ROLLUP_CUSTOMER.in"/>
    <connection from="ROLLUP_CUSTOMER.out" to="OUT_SUMMARY.in"/>
  </connections>
</graph>
