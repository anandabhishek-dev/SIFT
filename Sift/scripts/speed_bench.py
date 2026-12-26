"""Local, controlled simulated network. Run from Sift's root. No provider calls."""
import sys,asyncio
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from backend.engine.cache import Store
from backend.engine.pages import Pages
from backend.engine.reader import Reader
from backend.search.semantic import Semantic
from backend.search.service import Search,SearchCandidate
from backend.inspector.fetch import Document

class Source:
    def search(self,q,n,f):
        return [SearchCandidate(url=u,provider='test',provider_rank=i+1,title='') for i,u in enumerate(self.docs)],'test',False

    async def load(self,url,etag):
        await asyncio.sleep(2.5 if url.endswith('/slow') else .08)
        return Document(url,self.docs[url])

async def main():
    model=Semantic()
    print('BGE loaded:',bool(model.model),flush=True)
    for topic,role in [('Orchid webhook retries','engineering'),('Aster security incident','security'),('Birch seat pricing','sales')]:
        source=Source()
        first='https://manual.example/docs/guide'
        source.docs={first:'<title>'+topic+'</title><h2>'+topic+'</h2><p>Policy details for '+topic+'.</p>'+''.join(f'<h2>Appendix {i}</h2><p>'+('Unrelated general material for chapter '+str(i)+' ')*14+'</p>' for i in range(20))}
        for i,label in enumerate(['insurance','storage','integration','users','slow','limits','management','inventory']):
            source.docs['https://ref.example/'+label]=f'<title>{topic.split()[0]} {label}</title><p>'+(' '.join([str(i),label,'overview','details','report'])*32)+'</p>'
        store=Store(':memory:')
        pages=Pages(store,source.load)
        result=await Search(pages,model,source).find(topic,role,'any')
        outline=await Reader(pages,model).inspect(first,topic)
        best=next(x for x in outline['outline'] if x['slice_id']==outline['recommended_slice_id'])
        print(role,result['trace']['steps'],outline['trace']['elapsed_ms'],'correct page and section:',result['results'][0]['url']==first and best['heading']==topic,flush=True)
        await store.close()
asyncio.run(main())
