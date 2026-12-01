const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync(process.argv[2],'utf8');
class Element{
 constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.value='';this.checked=false;this.type='';}
 append(...nodes){this.children.push(...nodes)}
 prepend(...nodes){this.children.unshift(...nodes)}
 replaceChildren(){this.children=[]}
 querySelectorAll(selector){const all=this.children.flatMap(n=>[n,...n.querySelectorAll(selector)]);return all.filter(n=>selector==='[data-author-field]'?n.dataset.authorField!==undefined:n.dataset.announcementAuthor!==undefined)}
}
const byId={};const $=id=>byId[id]??(byId[id]=new Element('div'));
const document={createElement:tag=>new Element(tag),querySelectorAll:selector=>$('announcementAuthorRows').querySelectorAll(selector)};
const code=source.slice(source.indexOf('function renderAnnouncementSettings('));
const context={document,$,console};vm.createContext(context);vm.runInContext(code,context);
const original={followup_enabled:false,followup_start_delay_minutes:23,followup_unknown_hours:9,authors:[
 {handle:'thsottiaux',user_id:'1953337039510003712',trust:'trusted',enabled:true,identity_evidence:['https://x.com/thsottiaux'],reset_samples:[]},
 {handle:'ajambrosino',user_id:'58865213',trust:'candidate',enabled:true,identity_evidence:['https://ambrosino.io/'],reset_samples:[]}]};
context.renderAnnouncementSettings(original);
assert.equal($('announcementAuthorRows').children.length,6);
const config={};context.collectAnnouncementSettings(config);
assert.deepEqual(JSON.parse(JSON.stringify(config.authors)),original.authors);
assert.equal(config.followup_enabled,false);assert.equal(config.followup_start_delay_minutes,23);assert.equal(config.followup_unknown_hours,9);
assert.equal(config.official_changelog_enabled,false);assert.equal(config.original_fallback_enabled,false);
console.log('PASS source settings rendering and collection, author identities and explicit choices');
