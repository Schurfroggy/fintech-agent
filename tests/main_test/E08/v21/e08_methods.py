"""Only allowed full-source IDs differ; both arms see same top12 previews."""
from e08_common import candidate
import methods_v2 as v2
wire=v2.wire
retrieval=v2.retrieval
open_ids=v2.open_ids

def initial(visible,arm,kind):
 assert arm in {'E-A1','E-F3'}
 return v2.old_methods.initial(visible,arm,kind)

def next_messages(visible,messages,reply,opened,shown,kind,catalogue,*,arm,final):
 allowed=catalogue if arm=='E-A1' else catalogue[:5]
 # E-A1 remains byte-identical; E-F3's subsequent menu uses its allowed subset.
 return v2.next_messages(visible,messages,reply,opened,shown,kind,allowed,final)
