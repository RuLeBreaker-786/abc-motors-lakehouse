import boto3,os,json,hashlib,sys,unittest
from pathlib import Path
from moto import mock_aws
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/"build"/"processor.zip"))
from handler import handler
from core import FILES
bucket="abc-motors-dev-lake-test"

@mock_aws
class CloudTest(unittest.TestCase):
    def test_three_days(self):
        os.environ["LAKE_BUCKET"]=bucket
        os.environ["AWS_DEFAULT_REGION"]="us-east-1"
        client=boto3.client("s3")
        client.create_bucket(Bucket=bucket)
        def put(k,b):
            client.put_object(Bucket=bucket,Key=k,Body=b)
        def read():
            return client.get_object(Bucket=bucket,Key="audit/current.json")["Body"].read()
        def stage(n,invalid=False):
            prefix=f"bronze/DAY{n}/"
            checks={}
            for t in FILES[n]:
                name=t+".csv"
                raw=(root.parent/"input"/f"DAY{n}"/name).read_bytes()
                if invalid and "sales" in t:raw=raw.replace(b"SYNTHCAR",b"X")
                checks[name]=hashlib.sha256(raw).hexdigest()
                put(prefix+name,raw)
            path=prefix+"_manifest.json"
            put(path,json.dumps(dict(batch=f"DAY{n}",files=checks)))
            return {"manifest_key":path}
        with self.assertRaisesRegex(ValueError,"order"):handler(stage(2),None)
        self.assertEqual(handler(stage(1),None)["production"],18)
        first=read()
        with self.assertRaisesRegex(ValueError,"Rejected"):handler(stage(2,True),None)
        self.assertEqual(read(),first)
        self.assertEqual(handler(stage(2),None)["sales"],14)
        self.assertEqual(handler(stage(3),None)["net_revenue_inr"],"22059000.00")
        before=read()
        self.assertEqual(handler(stage(2),None)["status"],"REPLAY")
        self.assertEqual(read(),before)
        with self.assertRaisesRegex(ValueError,"Conflicting"):handler(stage(3,True),None)
        self.assertEqual(read(),before)
if __name__=="__main__": unittest.main()
