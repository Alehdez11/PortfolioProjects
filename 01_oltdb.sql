-- BigQuery Standard SQL. Development only. Tokens rendered by runner.
CREATE OR REPLACE TABLE `{{STAGE}}.oltdb_batch` AS
WITH a AS (
 SELECT obs_date, rqst_id, frst_nme, midl_nme, last_nme, nme_sfx_cde,
 phn_area_cde, phn_xchng_num, phn_sfx_num, drv_lic_num, addr_hse_num,
 geog_dir_cde, str_nme, addr_str_typ_cde, apt_num, city_nme, state_cde,
 zip_cde, zip_extnd_cde, ssn_log_dsc
 FROM `{{OL}}.oltdb_event_input_cleartext`
 WHERE obs_date >= @start_date AND obs_date < @end_date
 AND (@event_version IS NULL OR version = @event_version)
 AND (@event_instance IS NULL OR instance_id = @event_instance)
), b AS (
 SELECT obs_date, rqst_id, perm_id
 FROM `{{OL}}.oltdb_personal_addr_cleartext`
 WHERE obs_date >= @start_date AND obs_date < @end_date
 AND prdt_cde = '07000' AND data_src_cde = 'F' AND sbjct_ind_num = 1
 AND (@personal_version IS NULL OR version = @personal_version)
 AND (@personal_instance IS NULL OR instance_id = @personal_instance)
), joined AS (
 SELECT a.*, b.perm_id,
 `onetruust2prd-ns1-4857-320.common.Perm2Party`(b.perm_id) AS party_id,
 CONCAT(SUBSTR(a.rqst_id,1,10),' ',REPLACE(SUBSTR(a.rqst_id,12,8),'.',':'),SUBSTR(a.rqst_id,20,4)) AS legacy_text
 FROM a INNER JOIN b USING(rqst_id, obs_date)
)
SELECT *, CASE @request_format
 WHEN 'legacy' THEN SAFE_CAST(legacy_text AS DATETIME)
 WHEN 'db2' THEN SAFE.PARSE_DATETIME('%Y-%m-%d-%H.%M.%E*S', rqst_id)
 WHEN 'iso' THEN SAFE_CAST(rqst_id AS DATETIME)
 ELSE SAFE.PARSE_DATETIME(@request_format, rqst_id)
 END AS request_dt
FROM joined;
