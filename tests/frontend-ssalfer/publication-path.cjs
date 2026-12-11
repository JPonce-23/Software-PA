const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const root=path.resolve(__dirname,'../../frontend-ssalfer');
const read=p=>fs.readFileSync(path.join(root,p),'utf8');
function context(base='',page='dashboard.html',search=''){
 let address=new URL('https://qa.invalid'+base+'/'+page+search);
 const location={get href(){return address.href;},set href(value){address=new URL(value,address);},get origin(){return address.origin;},get pathname(){return address.pathname;},get search(){return address.search;}};
 const document={currentScript:{src:'https://qa.invalid'+base+'/js/utils/rutas.js'}};
 const window={location};const c=vm.createContext({window,document,location,URL,URLSearchParams,console});
 vm.runInContext(read('js/utils/rutas.js'),c);return c;
}
for(const base of ['', '/ssalfer']){
 test(`routes, API and downloads preserve publication prefix ${base||'root'}`,()=>{
  const c=context(base),r=c.window.SSALFER_RUTAS;
  for(const p of ['/dashboard.html','/pages/nucleoAgrario.html?id_proyecto_nucleo=151','/api/documentos/versiones/1/descarga']){
   assert.equal(r.url(p),base+p);assert.equal(r.url(r.url(p)),base+p);
  }
  for(const p of ['https://pa.gob.mx/','//other.invalid/a','blob:https://qa.invalid/a','#detalle'])assert.equal(r.url(p),p);
  vm.runInContext(read('js/env.js'),c);vm.runInContext(read('js/config.js'),c);
  assert.equal(c.window.SSALFER_CONFIG.API_BASE_URL,base+'/api');
 });
 test(`project nucleus card uses correct destination ${base||'root'}`,()=>{
  const c=context(base,'pages/fichaProyecto.html');
  const expr=read('js/fichaProyecto.js').match(/tarjeta\.href\s*=\s*([\s\S]*?);/)[1];
  c.nucleo={id_proyecto_nucleo:151};assert.equal(vm.runInContext(expr,c),base+'/pages/nucleoAgrario.html?id_proyecto_nucleo=151');
 });
 test(`login preserves safe return and rejects foreign destinations ${base||'root'}`,async()=>{
  for(const target of [base+'/pages/fichaProyecto.html?id=5','https://evil.invalid/pages/fichaProyecto.html','//evil.invalid/pages/mapa.html','/another-app/pages/mapa.html']){
   const c=context(base,'Index.html','?return_to='+encodeURIComponent(target));let ready;
   c.document.addEventListener=(_n,fn)=>{ready=fn;};c.document.getElementById=()=>({addEventListener(){}});
   c.window.AuthAPI={obtenerSesionActual:async()=>({user:{rol:'admin'}})};c.window.SSALFER_PERMISOS={acceso:()=>true};
   const script=read('Index.html').match(/<script>\s*([\s\S]*?)<\/script>/)[1];vm.runInContext(script,c);ready();
   await new Promise(resolve=>setImmediate(resolve));
   const expected=target===base+'/pages/fichaProyecto.html?id=5'?target:base+'/dashboard.html';
   assert.equal(c.window.location.href,'https://qa.invalid'+expected);
  }
 });
 test(`all HTML resources and links resolve inside publication ${base||'root'}`,()=>{
  const pages=['Index.html','dashboard.html',...fs.readdirSync(path.join(root,'pages')).filter(x=>x.endsWith('.html')).map(x=>'pages/'+x)];
  for(const page of pages){
   const source=read(page);assert.match(source,/<head>\s*<script src="(?:\.\/|\.\.\/)js\/utils\/rutas\.js"><\/script>/);
   const html=source.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,match=>match.split('>')[0]+'>');
   for(const match of html.matchAll(/\b(?:href|src|action)=["']([^"']+)["']/g)){
    const value=match[1];if(/^(?:https?:|data:|blob:|mailto:|tel:|#|\/\/)/.test(value))continue;
    const url=new URL(value,'https://qa.invalid'+base+'/'+page);
    assert.ok(url.pathname.startsWith(base+'/'),`${page}: ${value}`);
    if(/\.(?:js|css|png|svg|jpg|jpeg|html)$/i.test(url.pathname)) assert.ok(fs.existsSync(path.join(root,decodeURIComponent(url.pathname.slice(base.length+1)))),`${page}: missing ${value}`);
   }
  }
 });
}
test('explicit API configuration is retained',()=>{const c=context('/ssalfer');c.window.SSALFER_API_URL='/institution/api';vm.runInContext(read('js/env.js'),c);assert.equal(c.window.SSALFER_API_URL,'/institution/api');});

