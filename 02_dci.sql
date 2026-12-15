-- Runs only after the extraction gate in run_dci.py. Explicit projection, no deduplication.
CREATE OR REPLACE TABLE `{{STAGE}}.dci_candidate` AS
WITH inquiries AS (
{{CREDIT_SQL}}
), matched AS (
 SELECT a.*, b.inq_tsp, b.isub_pfx_cde, b.isub_cde, b.ecoa_cde,
 b.user_src_id, b.upd_meth_cde, b.prms_purp_rsn_cde, b.acct_typ_cde,
 b.inq_cls_cde, b.orgn_rqstr_nme
 FROM `{{STAGE}}.oltdb_batch` a
 INNER JOIN inquiries b ON a.party_id = b.party_id
 AND TIMESTAMP_TRUNC(TIMESTAMP(a.request_dt,@timezone), MILLISECOND)
 = TIMESTAMP_TRUNC(b.inq_tsp,MILLISECOND)
)
SELECT CAST(party_id AS STRING) AS PARTY_ID, perm_id AS PERM_ID,
 CAST(obs_date AS STRING) AS INQ_DATE, frst_nme AS FRST_NME,
 midl_nme AS MIDL_NME, last_nme AS LAST_NME, nme_sfx_cde AS NME_SFX_CDE,
 phn_area_cde AS PHN_AREA_CDE, phn_xchng_num AS PHN_XCHNG_NUM,
 phn_sfx_num AS PHN_SFX_NUM, drv_lic_num AS DRIV_LIC_NUM,
 addr_hse_num AS ADD_NUM, geog_dir_cde AS DIRPREFIX, str_nme AS STREET,
 addr_str_typ_cde AS SFX_2, apt_num AS UNIT, city_nme AS CITY,
 state_cde AS STATECODE, zip_cde AS ZIP, zip_extnd_cde AS ZIP4,
 ssn_log_dsc AS ISSN,
 inq_tsp AS INQ_TSP,
 isub_pfx_cde AS ISUB_PFX_CDE, isub_cde AS ISUB_CDE, ecoa_cde AS ECOA_CDE,
 user_src_id AS USER_SRC_ID, CAST(upd_meth_cde AS STRING) AS UPD_METH_CDE,
 prms_purp_rsn_cde AS PRMS_PURP_RSN_CDE, acct_typ_cde AS ACCT_TYP_CDE,
 inq_cls_cde AS INQ_CLS_CDE, orgn_rqstr_nme AS ORGN_RQSTR_NME
FROM matched;
