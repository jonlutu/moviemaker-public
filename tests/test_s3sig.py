"""SigV4 signing checked against Amazon's own published examples, and the delete whitelist. No network."""
import tests                      # noqa: F401  FIRST: points the data folder at a throw-away place
import datetime
import unittest

from lib import s3sig

# From "Authenticating Requests: Using the Authorization Header (AWS Signature Version 4)", Amazon S3 API Reference.
ACCESS, SECRET = "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"
WHEN = datetime.datetime(2013, 5, 24, 0, 0, 0, tzinfo=datetime.timezone.utc)
HOST = "https://examplebucket.s3.amazonaws.com"


class Signing(unittest.TestCase):
    def sig(self, url, **kw):
        return s3sig.sign("GET", url, "us-east-1", ACCESS, SECRET, now=WHEN, **kw)

    def test_get_object_with_range(self):
        h = self.sig(HOST + "/test.txt", headers={"Range": "bytes=0-9"})
        self.assertEqual(h["Authorization"],
                         "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request,"
                         "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date,"
                         "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")
        self.assertEqual(h["x-amz-date"], "20130524T000000Z")
        self.assertEqual(h["x-amz-content-sha256"], s3sig.EMPTY_SHA256)

    def test_query_strings_are_sorted_and_encoded(self):
        self.assertTrue(self.sig(HOST + "/?max-keys=2&prefix=J")["Authorization"].endswith(
            "Signature=34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"))
        self.assertTrue(self.sig(HOST + "/?lifecycle")["Authorization"].endswith(
            "Signature=fea454ca298b7da1c68078a5d1bdbfbbe0d65c699e0f91ac7a200a0136783543"))

    def test_region_and_method_change_the_signature(self):
        a = s3sig.sign("GET", HOST + "/a.mp4", "XX-1", ACCESS, SECRET, now=WHEN)["Authorization"]
        b = s3sig.sign("DELETE", HOST + "/a.mp4", "XX-1", ACCESS, SECRET, now=WHEN)["Authorization"]
        self.assertIn("/20130524/XX-1/s3/aws4_request", a)
        self.assertNotEqual(a, b)


class DeleteWhitelist(unittest.TestCase):
    def test_only_own_output_videos_can_be_deleted(self):
        self.assertTrue(s3sig.own_output_key("outputs/3f2a9c1e-77aa-4c1d-9d2e-aaaaaaaaaaaa-u1/mm_00001_.mp4"))
        for key in ("models/loras/h3_realism_people.safetensors", "outputs/", "outputs/abc/x.mp4", "outputs/../models/x.mp4",
                    "outputs/3f2a9c1e-77aa-4c1d/../../models/a.mp4", "outputs/3f2a9c1e-77aa-4c1d/sub/a.mp4",
                    "outputs/3f2a9c1e-77aa-4c1d/a.safetensors", "/outputs/3f2a9c1e-77aa-4c1d/a.mp4", "", None):
            self.assertFalse(s3sig.own_output_key(key), key)
        with self.assertRaises(s3sig.S3Error):
            s3sig.delete("models/vae/minimax_h3_video_vae_fp16.safetensors")
