from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo
import re
from address_parser import parse_street, UNITS

PROJECT='onetruust2prd-ns1-4857-320'
ROOT=Path(__file__).resolve().parent
COLS='party_id, inq_tsp, isub_pfx_cde, isub_cde, ecoa_cde, user_src_id, upd_meth_cde, prms_purp_rsn_cde, acct_typ_cde, inq_cls_cde, orgn_rqstr_nme'

class Pipeline:
    def __init__(self, config):
        from google.cloud import bigquery as bq
        self.bq=bq; self.c=config.copy(); self.audit=[]
        for k in ('ol','g2','stage'):
            if not re.fullmatch(r'[a-zA-Z0-9_-]+\.[a-zA-Z0-9_]+',self.c[k]): raise ValueError(k+' must be project.dataset')
        if not self.c['stage'].endswith('_dev') or self.c['stage'] in (self.c['ol'],self.c['g2']): raise ValueError('Use isolated dataset ending _dev')
        if 'REPLACE' in self.c['ol']: raise ValueError('Configure OL dataset')
        self.start=date.fromisoformat(self.c['start_date']); self.end=date.fromisoformat(self.c['end_date'])
        if self.start>=self.end: raise ValueError('Invalid interval')
        if self.c['max_bytes_billed']<=0: raise ValueError('Set cost cap')
        ZoneInfo(self.c['timezone'])
        self.client=bq.Client(project=self.c.get('billing_project',PROJECT),location=self.c['location'])
        self.base=self.c['stage']; self.run_id=uuid4().hex[:12]
        self.stage=self.base; self.done=set()
        # Each run uses isolated table names in the approved development dataset.
    def table(self,n): return f'{self.base}.{n}_{self.run_id}'
    def render(self,n,**extra):
        text=(ROOT/'sql'/n).read_text()
        for k,v in dict(OL=self.c['ol'],STAGE=self.stage,**extra).items(): text=text.replace('{{'+k+'}}',v)
        if '{{' in text: raise ValueError('Unresolved SQL token')
        return self.rewrite(text)
    def rewrite(self,s):
        return re.sub(r'`'+re.escape(self.base)+r'\.([a-z_]+)`',lambda m:'`'+self.table(m[1])+'`',s)
    def run(self,sql,params=()):
        bq=self.bq
        cfg=bq.QueryJobConfig(query_parameters=[bq.ScalarQueryParameter(*x) for x in params],maximum_bytes_billed=self.c['max_bytes_billed'],labels={'pipeline':'idvision','run':self.run_id})
        job=self.client.query(sql,job_config=cfg,location=self.c['location'])
        try: rows=job.result()
        except Exception as e:
            raise RuntimeError(f'BigQuery job {job.job_id} failed ({type(e).__name__}); inspect authorized console') from None
        m=dict(job_id=job.job_id,bytes_processed=job.total_bytes_processed,bytes_billed=job.total_bytes_billed)
        self.audit.append(m); print(m)
        return rows
    def metrics(self,sql,params=()):
        m=dict(next(iter(self.run(self.rewrite(sql),params))).items()); print(m); return m
    def connect(self):
        self.metrics('SELECT 1 AS connected')
        ds=self.client.get_dataset(self.base)
        if ds.location.lower()!=self.c['location'].lower(): raise ValueError('Destination location mismatch')
        self.done.add('connect')
    def require(self,*stages):
        if not set(stages)<=self.done: raise RuntimeError('Complete stages: '+', '.join(stages))
    def extract(self, reuse_oltdb=False):
        """Resume only with the existing OL table from the same run and unchanged extraction configuration."""
        self.require('connect'); self.done.intersection_update({'connect','reference'})
        p=[('start_date','DATE',self.start),('end_date','DATE',self.end),('request_format','STRING',self.c['request_format'])]
        p += [(x,'INT64',self.c.get(x)) for x in ('event_version','event_instance','personal_version','personal_instance')]
        if reuse_oltdb:
            self.client.get_table(self.table('oltdb_batch'))
            print('Reusing OL TDB batch:', self.table('oltdb_batch'))
        else:
            self.run(self.render('01_oltdb.sql'),p)
        s=self.base
        m=self.metrics(f'''SELECT COUNT(*) n,COUNTIF(request_dt IS NULL) invalid_datetime,COUNTIF(party_id IS NULL) null_party,MIN(DATE(request_dt)) min_day,MAX(DATE(request_dt)) max_day,COUNT(DISTINCT TO_JSON_STRING(STRUCT(rqst_id,obs_date))) request_keys FROM `{s}.oltdb_batch`''')
        if not m['n'] or m['invalid_datetime']:
            for row in self.run(self.rewrite(f'''SELECT REGEXP_REPLACE(rqst_id,r'[^.:/ _-]','X') shape,COUNT(*) n FROM `{s}.oltdb_batch` WHERE request_dt IS NULL GROUP BY shape ORDER BY n DESC LIMIT 5''')): print(dict(row.items()))
            raise RuntimeError('Empty batch or invalid datetime. Adjust format/config; no DCI created.')
        eligible = m['n'] - m['null_party']
        if not eligible:
            raise RuntimeError('All PARTY_ID values are NULL; no DCI matches possible.')
        if m['null_party']:
            print(f"WARNING: {m['null_party']:,} rows ({100*m['null_party']/m['n']:.4f}%) with NULL PARTY_ID cannot match the legacy INNER JOIN; retained in OL batch for audit.")
        print(f'Eligible OL rows (non-null PARTY_ID): {eligible:,}')
        tz=[('timezone','STRING',self.c['timezone'])]
        bounds=self.metrics(f'''SELECT MIN(TIMESTAMP(request_dt,@timezone)) lo,MAX(TIMESTAMP(request_dt,@timezone)) hi FROM `{s}.oltdb_batch` WHERE party_id IS NOT NULL''',tz)
        # Route by actual reconstructed timestamp bounds; historical boundaries from user diagnostics.
        from datetime import datetime, timezone
        cut1=datetime(2025,1,1,6,tzinfo=timezone.utc); cut2=datetime(2026,1,1,6,tzinfo=timezone.utc)
        lo,hi=bounds['lo'],bounds['hi']; ids=[]
        if lo<cut1: ids.append(1)
        if hi>=cut1 and lo<cut2: ids.append(2)
        if hi>=cut2: ids.append(3)
        ids=self.c.get('credit_tables') or ids
        if not ids or any(i not in (1,2,3) for i in ids): raise ValueError('Invalid credit sources')
        print('Credit sources:',ids)
        union='\nUNION ALL\n'.join(f'SELECT {COLS} FROM `{self.c["g2"]}.credit_inquiry_{i}` WHERE inq_tsp >= @lo AND inq_tsp < @hi' for i in sorted(set(ids)))
        # Truncate bounds to milliseconds; include all microseconds in the final millisecond.
        lo=lo.replace(microsecond=lo.microsecond//1000*1000); hi=hi.replace(microsecond=hi.microsecond//1000*1000)+timedelta(milliseconds=1)
        self.run(self.render('02_dci.sql',CREDIT_SQL=union),tz+[('lo','TIMESTAMP',lo),('hi','TIMESTAMP',hi)])
        d=self.metrics(f'SELECT COUNT(*) n FROM `{s}.dci_candidate`')
        if not d['n']: raise RuntimeError('No DCI matches; check timezone and format')
        print('DCI / OL join rows:',d['n']/m['n'],'(not a match rate; multiplicities possible)')
        print('DCI / eligible OL rows:',d['n']/eligible,'(not a match rate; multiplicities possible)')
        self.done.add('extract')
    def reference(self):
        self.require('connect'); self.done.difference_update({'reference','keys','validate','publish'})
        bq=self.bq
        cfg=bq.LoadJobConfig(schema=[bq.SchemaField('ZIP','STRING'),bq.SchemaField('USPSCITY','STRING')],source_format=bq.SourceFormat.CSV,field_delimiter='\t',skip_leading_rows=1,max_bad_records=0,write_disposition='WRITE_TRUNCATE')
        with open(self.c['zip_file'],'rb') as f: job=self.client.load_table_from_file(f,self.table('zip_raw'),job_config=cfg,location=self.c['location']); job.result()
        s=self.base
        self.run(self.rewrite(f'''CREATE OR REPLACE TABLE `{s}.zip_reference` AS SELECT IF(LENGTH(ZIP)<5,LPAD(ZIP,5,'0'),ZIP) ZIP,USPSCITY FROM `{s}.zip_raw`'''))
        m=self.metrics(f'''SELECT COUNT(*) n,COUNT(DISTINCT ZIP) unique_zip,COUNTIF(ZIP IS NULL OR NOT REGEXP_CONTAINS(ZIP,r'^[0-9]{{5}}$')) invalid_zip FROM `{s}.zip_reference`''')
        if not m['n'] or m['n']!=m['unique_zip'] or m['invalid_zip']: raise RuntimeError('Invalid or duplicate ZIP reference')
        self.done.add('reference')
    def prepare(self):
        self.require('extract'); self.done.difference_update({'prepare','parse','keys','validate','publish'})
        self.run(self.render('03_prepare.sql'),[('unit_prefix_regex','STRING','|'.join('^'+re.escape(u)+'#? *' for u in UNITS))])
        self.done.add('prepare')
    def parse(self):
        self.require('prepare'); self.done.difference_update({'parse','keys','validate','publish'})
        if not self.c['allow_address_transfer']: raise RuntimeError('Set allow_address_transfer=True ONLY if cleartext addresses may be processed in corporate Posit')
        s=self.base; bq=self.bq
        # Only distinct street strings, never person identifiers, ZIP, name or phone.
        self.run(self.rewrite(f'CREATE OR REPLACE TABLE `{s}.unique_streets` AS SELECT DISTINCT parser_input FROM `{s}.prepared`'))
        fields=['parser_input','parsed_whole','parsed_num','street_parsed','parsed_unit','parsed_dir','parsed_type','parsed_dir_suffix']
        schema=[bq.SchemaField(x,'STRING') for x in fields]+[bq.SchemaField('regex_matched','BOOL')]
        target=self.table('parsed'); self.client.delete_table(target,not_found_ok=True); self.client.create_table(bq.Table(target,schema=schema))
        rows=self.run(self.rewrite(f'SELECT parser_input FROM `{s}.unique_streets`'))
        chunk=[]; n=0
        def flush():
            cfg=bq.LoadJobConfig(schema=schema,write_disposition='WRITE_APPEND')
            job=self.client.load_table_from_json(chunk,target,job_config=cfg,location=self.c['location']); job.result(); self.audit.append({'job_id':job.job_id,'loaded_rows':job.output_rows})
        for row in rows:
            chunk.append(dict(parser_input=row.parser_input,**parse_street(row.parser_input))); n+=1
            if len(chunk)>=self.c.get('parser_batch_size',50000): flush(); chunk.clear()
        if chunk: flush(); chunk.clear()
        m=self.metrics(f'SELECT COUNT(*) n,COUNT(DISTINCT parser_input) unique_n,COUNTIF(NOT regex_matched) unmatched FROM `{s}.parsed`')
        if n!=m['n'] or n!=m['unique_n']: raise RuntimeError('Parser cardinality mismatch')
        self.done.add('parse')
    def keys(self):
        self.require('parse','reference'); self.done.difference_update({'keys','validate','publish'})
        self.run(self.render('04_matchkeys.sql'),[('timezone','STRING',self.c['timezone'])]); self.done.add('keys')
    def validate(self, *, max_matchkey_overlength_rows=0):
        """Strict by default. A development-only exception permits a bounded
        number of 31-character MATCHKEY values without changing their contents.
        Other length violations, missing rows, unexpected nulls and keys longer
        than 31 characters always fail. Publication still requires approval.
        """
        self.require('keys')
        self.done.difference_update({'validate','publish'})
        if (isinstance(max_matchkey_overlength_rows, bool)
                or not isinstance(max_matchkey_overlength_rows, int)
                or max_matchkey_overlength_rows < 0):
            raise ValueError('max_matchkey_overlength_rows must be a nonnegative integer')
        s = self.base
        other_limits = {
            'matchkey_unitneutral':30, 'INPUT_ADD_NUM':20,
            'INPUT_DIRPREFIX':10, 'INPUT_STREET':56, 'INPUT_SFX_2':36,
            'INPUT_UNIT_NUM':16, 'INPUT_CITY':40, 'ISUB_PFX_CDE':8,
            'ISUB_CDE':8, 'ACCT_TYP_CDE':6, 'ECOA_CDE':6
        }
        other = ' OR '.join(f'LENGTH({col})>{limit}' for col,limit in other_limits.items())
        m = self.metrics(f'''SELECT COUNT(*) n,
            COUNTIF(matchkey='-9999') invalid_key,
            COUNTIF(matchkey_unitneutral='-9999') invalid_neutral,
            COUNTIF(PHONE='-9999') invalid_phone,
            COUNTIF(ISSN='-9999') invalid_issn,
            COUNTIF(LENGTH(matchkey)>30 OR {other}) overlength,
            COUNTIF(LENGTH(matchkey)>30) matchkey_overlength,
            COUNTIF(LENGTH(matchkey)>31) matchkey_over_31,
            MAX(LENGTH(matchkey)) max_matchkey_length,
            COUNTIF({other}) other_overlength,
            COUNTIF(PARTY_ID IS NULL OR INQ_TSP IS NULL OR INQ_TSP_YMD IS NULL
            OR matchkey IS NULL OR matchkey_unitneutral IS NULL) unexpected_null
            FROM `{s}.matchkeys_candidate`''')
        a = self.metrics(f'SELECT COUNT(*) n FROM `{s}.dci_candidate`')
        report = dict(m, dci_rows=a['n'],
                      max_matchkey_overlength_rows=max_matchkey_overlength_rows)
        errors = []
        if m['n'] != a['n']: errors.append('DCI/candidate row count mismatch')
        if not m['n']: errors.append('Empty candidate')
        if m['unexpected_null']: errors.append('Unexpected nulls')
        if m['other_overlength']: errors.append('Other legacy length violations')
        if m['matchkey_over_31']: errors.append('MATCHKEY length exceeds 31')
        if m['matchkey_overlength'] > max_matchkey_overlength_rows:
            errors.append('MATCHKEY length exceeds allowed exception count')
        report['quality_status'] = ('FAILED' if errors else
                                    'PASSED_WITH_DEV_EXCEPTION' if m['matchkey_overlength'] else 'PASSED')
        self.audit.append({'stage':'quality_validation','run_id':self.run_id,**report})
        if errors:
            raise RuntimeError('Quality gate failed: ' + '; '.join(errors))
        if m['matchkey_overlength']:
            print(f"WARNING: Development-only exception accepted for {m['matchkey_overlength']:,} MATCHKEY rows of 31 characters. Values retained unchanged. Legacy compatibility NOT certified.")
        self.done.add('validate')
        return report
    def publish_dev(self):
        self.require('validate')
        if not self.c['approve_dev_publish']: raise RuntimeError('Explicit approval required for development candidate publication')
        self.run(self.rewrite(f'CREATE OR REPLACE TABLE `{self.base}.inquiry_matchkeys` PARTITION BY DATE_TRUNC(INQ_TSP_YMD,MONTH) AS SELECT * FROM `{self.base}.matchkeys_candidate`'))
        self.done.add('publish'); print('Development candidate:',self.table('inquiry_matchkeys'))
    def cleanup(self):
        # Explicit invocation only; preserves final candidate and audit.
        for name in ('oltdb_batch','dci_candidate','prepared','unique_streets','parsed','zip_raw','zip_reference','matchkeys_candidate'):
            self.client.delete_table(self.table(name),not_found_ok=True)
        self.done.intersection_update({'connect','publish'})
    def reconcile(self, legacy_table):
        """Compare exact 17-field multisets against a pre-aligned legacy batch in BigQuery.
        Legacy table must already contain exactly the same processing period and types.
        No row contents are returned to the notebook.
        """
        self.require('keys')
        if not re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_]+\.[A-Za-z0-9_]+',legacy_table): raise ValueError('Use project.dataset.table')
        cols='PARTY_ID,INQ_TSP,ISSN,matchkey,matchkey_unitneutral,PHONE,INQ_TSP_YMD,INPUT_ADD_NUM,INPUT_DIRPREFIX,INPUT_STREET,INPUT_SFX_2,INPUT_UNIT_NUM,INPUT_CITY,ISUB_PFX_CDE,ISUB_CDE,ACCT_TYP_CDE,ECOA_CDE'
        return self.metrics(f'''WITH a AS (SELECT TO_JSON_STRING(STRUCT({cols})) k,COUNT(*) n FROM `{self.base}.matchkeys_candidate` GROUP BY k),
        b AS (SELECT TO_JSON_STRING(STRUCT({cols})) k,COUNT(*) n FROM `{legacy_table}` GROUP BY k)
        SELECT COALESCE(SUM(IFNULL(a.n,0)),0) candidate_rows,COALESCE(SUM(IFNULL(b.n,0)),0) legacy_rows,
        COALESCE(SUM(LEAST(IFNULL(a.n,0),IFNULL(b.n,0))),0) identical_rows,
        COALESCE(SUM(GREATEST(IFNULL(a.n,0)-IFNULL(b.n,0),0)),0) candidate_only,
        COALESCE(SUM(GREATEST(IFNULL(b.n,0)-IFNULL(a.n,0),0)),0) legacy_only FROM a FULL OUTER JOIN b USING(k)''')
    def alternate_projection(self):
        """Schema-only projection; not the alternate3 legacy algorithm."""
        self.require('validate')
        if not self.c.get('approve_alternate_schema_only',False): raise RuntimeError('Alternate3 generator is unknown. Explicit schema-only approval required.')
        s=self.base
        m=self.metrics(f'''SELECT COUNTIF(LENGTH(INPUT_ADD_NUM)>10 OR LENGTH(INPUT_STREET)>36 OR LENGTH(INPUT_SFX_2)>16 OR LENGTH(INPUT_UNIT_NUM)>10 OR LENGTH(INPUT_CITY)>20 OR LENGTH(ISUB_PFX_CDE)>4) overlength FROM `{s}.matchkeys_candidate`''')
        if m['overlength']: raise RuntimeError('Alternate3 lengths exceeded; no silent truncation')
        self.run(self.rewrite(f'''CREATE OR REPLACE TABLE `{s}.alternate_schema_candidate` AS SELECT PARTY_ID,INQ_TSP,ISSN,matchkey,matchkey_unitneutral,PHONE,TIMESTAMP(INQ_TSP_YMD,@timezone) AS INQ_TSP_YMD,INPUT_ADD_NUM,INPUT_DIRPREFIX,INPUT_STREET,INPUT_SFX_2,INPUT_UNIT_NUM,INPUT_CITY,ISUB_CDE,ISUB_PFX_CDE FROM `{s}.matchkeys_candidate`'''),[('timezone','STRING',self.c['timezone'])])
        print('Schema-only candidate:',self.table('alternate_schema_candidate'))
