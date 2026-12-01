import os
import tempfile
# All automated tests use their own database and never touch household data.
_test_data=tempfile.TemporaryDirectory(prefix='menukeeper-test-')
os.environ['DATA_DIR']=_test_data.name
os.environ['OPENAI_API_KEY']=''
# A developer's .env may set a household password; tests cover both states explicitly.
os.environ['HOUSEHOLD_PASSWORD']=''