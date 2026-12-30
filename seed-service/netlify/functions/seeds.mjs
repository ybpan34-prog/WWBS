import { getStore } from '@netlify/blobs';
import { readSeed, supportedActions } from '../../lib/seed-wire.mjs';

const normalize = value => value.normalize('NFKC').toLowerCase();
const encode = value => Buffer.from(value).toString('hex');
const response = (body,status=200) => Response.json(body,{status,headers:{'Cache-Control':'no-store'}});

export async function handle(request, store) {
  const url=new URL(request.url);
  try {
    if(request.method==='POST') {
      if(Number(request.headers.get('content-length')||0)>32768)return response({error:'上传内容过大'},413);
      const text=await request.text();
      if(Buffer.byteLength(text)>32768)return response({error:'上传内容过大'},413);
      const data=JSON.parse(text);
      if(data?.action==='like'||data?.action==='unlike') {
        const id=String(data?.id||'');
        const clientId=String(data?.clientId||'');
        if(!/^[0-9a-f]{24}$/.test(id))return response({error:'种子编号无效'},400);
        if(!/^[0-9a-zA-Z_-]{8,64}$/.test(clientId))return response({error:'客户端标识无效'},400);
        const existing=await store.get('records/'+id,{type:'json'});
        if(!existing)return response({error:'未找到该种子'},404);
        const likeKey=`likes/${id}/${clientId}`;
        const prevLike=await store.get(likeKey,{type:'json'});
        const wasLiked=Boolean(prevLike?.liked);
        const wantLiked=data.action==='like';
        const statsKey='stats/'+id;
        const stats=(await store.get(statsKey,{type:'json'}))||{downloads:0,likes:0};
        let likes=Math.max(0,Number(stats.likes)||0);
        const downloads=Math.max(0,Number(stats.downloads)||0);
        if(wantLiked&&!wasLiked) {
          likes+=1;
          await store.setJSON(likeKey,{liked:true});
          await store.setJSON(statsKey,{downloads,likes});
        } else if(!wantLiked&&wasLiked) {
          likes=Math.max(0,likes-1);
          await store.setJSON(likeKey,{liked:false});
          await store.setJSON(statsKey,{downloads,likes});
        }
        return response({id,likes,downloads,liked:wantLiked});
      }
      const authorInput=data?.author ?? '';
      if (typeof authorInput!=='string' || /[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u.test(authorInput)
          || Array.from(authorInput.trim()).length>24) {
        return response({error:'作者名称最多 24 字，且只能填写一行。'},400);
      }
      const descInput=data?.description ?? '';
      const normalizedDesc=typeof descInput==='string'
        ? descInput.replace(/\r\n?/g,'\n').trim()
        : null;
      if (normalizedDesc===null
          || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u.test(normalizedDesc)
          || Array.from(normalizedDesc).length>200) {
        return response({error:'简介最多 200 字。'},400);
      }
      const author=authorInput.trim(), parsed=readSeed(data?.seed);
      const item={id:parsed.id,name:parsed.name,seed:parsed.seed,modules:parsed.modules,
                  order:parsed.order,times:parsed.times,created:new Date().toISOString()};
      if(author)item.author=author;
      if(normalizedDesc)item.description=normalizedDesc;
      const key='records/'+item.id;
      const created=await store.setJSON(key,item,{onlyIfNew:true});
      const record=created.modified?item:await store.get(key,{type:'json'});
      if(!record)throw new Error('保存未完成，请重新上传');
      // Immutable per-record indexes: no shared counters or concurrent updates.
      const nameKey=encode(normalize(record.name));
      await Promise.all([...new Set(Array.from(normalize(record.name)))].map(character =>
        store.setJSON(`index/${encode(character)}/${nameKey}/${record.id}`,record,{onlyIfNew:true})));
      return response({item:record,duplicate:!created.modified},created.modified?201:200);
    }
    if(request.method!=='GET')return response({error:'不支持该请求'},405);
    if(url.searchParams.has('health')) {
      return response({ok:true,format:5,authorNames:true,authorSearch:true,descriptions:true,downloads:true,likes:true,actions:supportedActions});
    }
    const id=url.searchParams.get('id');
    if(id) {
      if(!/^[0-9a-f]{24}$/.test(id))return response({error:'种子编号无效'},400);
      const item=await store.get('records/'+id,{type:'json'});
      if(!item)return response({error:'未找到该种子'},404);
      const statsKey='stats/'+id;
      const prev=(await store.get(statsKey,{type:'json'}))||{downloads:0,likes:0};
      const downloads=Math.max(0,Number(prev.downloads)||0)+1;
      const likes=Math.max(0,Number(prev.likes)||0);
      await store.setJSON(statsKey,{downloads,likes});
      return response({item:{...item,downloads,likes}});
    }
    const query=normalize((url.searchParams.get('name')||'').trim());
    const authorQuery=normalize((url.searchParams.get('author')||'').trim());
    if(Array.from(query).length>10)return response({error:'名称最多10个字'},400);
    if(Array.from(authorQuery).length>24)return response({error:'作者名称最多24个字'},400);
    const prefix=query?`index/${encode(Array.from(query)[0])}/`:'records/';
    const records=[], seen=new Set();
    let scanned=0, truncated=false;
    for await (const page of store.list({prefix,paginate:true})) {
      const keys=[];
      for(const entry of page.blobs) {
        if(++scanned>5000) {truncated=true;break;}
        if(query) {
          const storedName=Buffer.from(entry.key.split('/')[2],'hex').toString('utf8');
          if(!storedName.includes(query))continue;
        }
        keys.push(entry.key);
      }
      // Read bounded batches, then select by upload time rather than blob-key
      // order. Old records remain visible without an index migration.
      for(let offset=0;offset<keys.length;offset+=20) {
        const batch=await Promise.all(keys.slice(offset,offset+20).map(key=>store.get(key,{type:'json'})));
        for(const item of batch) {
          if(item&&!seen.has(item.id)) {
            if(authorQuery) {
              const storedAuthor=typeof item.author==='string'?normalize(item.author):'';
              if(!storedAuthor.includes(authorQuery))continue;
            }
            seen.add(item.id);
            const {seed,...summary}=item;
            records.push(summary);
          }
        }
        records.sort((a,b)=>b.created.localeCompare(a.created)||a.id.localeCompare(b.id));
        if(records.length>50) {records.length=50;truncated=true;}
      }
      if(scanned>5000)break;
    }
    const statsList=await Promise.all(records.map(r=>store.get('stats/'+r.id,{type:'json'})));
    for(let i=0;i<records.length;i++) {
      const st=statsList[i]||{};
      records[i].downloads=Math.max(0,Number(st.downloads)||0);
      records[i].likes=Math.max(0,Number(st.likes)||0);
    }
    return response({items:records,truncated});
  } catch(error) {
    if(error instanceof SyntaxError||/种子|模块|角色|驻场|名称|参数|格式/.test(error.message))return response({error:error.message},400);
    console.error('Seed library failed',error.message);
    return response({error:'种子库暂时不可用，请稍后重试'},503);
  }
}

export default async request => handle(request,getStore({name:'wwbs-public-seeds-v1',consistency:'strong'}));
export const config={method:['GET','POST'],rateLimit:{action:'rate_limit',aggregateBy:'ip',windowSize:60,windowLimit:60}};
