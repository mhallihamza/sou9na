const assert=require("node:assert/strict");
const {chromium}=require(process.env.SOU9NA_QA_PLAYWRIGHT);
const path=require("node:path");
const root=process.env.SOU9NA_BIDPREP_QA_DIR;
const origin=process.env.SOU9NA_BIDPREP_TEST_URL ?? "http://127.0.0.1:3034";
const fixed="2026-12-15";
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
 for(const ar of [false,true]){
  const width=ar?390:1440;
  const ctx=await browser.newContext({viewport:{width,height:ar?844:1000},acceptDownloads:true});
  await ctx.addInitScript(ar=>{
   localStorage.setItem("sou9na_auth",JSON.stringify({role:"entreprise",token:"test"}));
   localStorage.setItem("sou9na-lang",ar?"ar":"fr");
  },ar);
  const row={id:"room-test",reference:"TEST-UI/2026",title:"Fourniture et installation de matériel informatique",lot:0,readiness:"draft",scope_reviewed:false,analysis_revision:"qa"};
  const room={room:row,items:[
    {id:"memo",title:"Note sur les moyens humains et techniques",requirement:"Décrivez les moyens humains et techniques consacrés à l’exécution du marché.",source:{filename:"RC.pdf",pages:"4",article:"Article 6",initial_stage:"submission",area:"technical",section:"technical",mandatory:true},stage:"submission",document_status:"missing"},
    {id:"identification",title:"Fiche d’identité",requirement:"Joindre la fiche d’identité et vérifier le signataire.",source:{filename:"RC.pdf",pages:"2",article:"Article 3",initial_stage:"submission",mandatory:true},stage:"submission",document_status:"missing"},
  ],drafts:[],rfqs:[],lines:[],estimate:"75300",assumptions:{},workspace_enabled:true,progress:{completed:0,total:2},
    pricing:{ht:"0",vat:"0",ttc:"0",profit:null,margin:null,complete:false},audit:[{code:"pricing",severity:"blocker",message:"Chiffrage incomplet."}]};
  let uploaded=false, followed=false, complete=false, approved=false, opened=0, supplierSaved=false, section=null, proofLinked=false;
  let documentTitle="Justificatif QA";
  let tracking=[];
  const currentRoom=()=>({...room,room:{...row,readiness:approved?"ready":"draft"},sections:section?[section]:[],
    lines:complete?[{id:"one",number:"1",designation:"Poste de travail",unit:"U",quantity:"2",unit_price:"100.00",line_ht:"200.00",vat:"20"}]:[],
    progress:{completed:Number(proofLinked)+Number(!!section?.approved_at),total:2},
    items:room.items.map(item=>item.id==="identification" && proofLinked
      ? {...item,document_version_id:"v1",filename:"qa.pdf",confirmation:"reviewed",document_status:"valid"} : item),
    pricing:{...room.pricing,complete,ht:complete?"200":"0",vat:complete?"40":"0",ttc:complete?"240":"0"},
    audit:[
      ...(proofLinked?[]:[{code:"piece",severity:"blocker",item_id:"identification",message:"Fiche d’identité · Pièce à joindre."}]),
      ...(section?.approved_at?[]:[{code:"proposal_section",severity:"blocker",area:"technical",section:"technical",message:"Approche technique · Brouillon à relire."}]),
      ...(complete?[]:room.audit),
    ]});
  await ctx.route("**/api/**",async route=>{
   const url=new URL(route.request().url());
   const p=url.pathname.replace("/api/preparation","");
   if(p==="/api/opportunity-detail")return route.fulfill({json:{company:{company_id:"test-company",name:"Atlas Réseaux & Maintenance"},opportunity:{id:row.reference,source_ref:row.reference,official_title:row.title,title:{fr:row.title,ar:"توريد وتركيب معدات معلوماتية"},buyer:{fr:"Acheteur de démonstration",ar:"صاحب الصفقة التجريبية"},deadline:"2026-12-15",deadline_time:"10:00",amount:75300,multi_lot:false,saved:followed}}});
   if(p==="/api/opportunity-save"){ followed=true; return route.fulfill({json:{saved:true}}); }
   if(p==="/capabilities")return route.fulfill({json:{enabled:true,rfq_email:false,supplier_discovery:true}});
   if(p==="/vault"){
    if(route.request().method()==="POST"){
      const sent=route.request().postDataJSON();
      assert.equal(sent.issuer,"QA"); assert.equal(sent.filename,"qa.pdf"); uploaded=true;
    }
    return route.fulfill({json:{types:[{code:"technical",label_ar:"بطاقة تقنية",label_fr:"Fiche technique"}],
      documents:uploaded?[{id:"doc",version_id:"v1",title:documentTitle,filename:"qa.pdf",status:"expiring",scan_status:"clean",document_type:"technical",expiry_date:fixed}]:[]}});
   }
   if(p==="/vault/doc"&&route.request().method()==="PATCH"){
    assert.deepEqual(route.request().postDataJSON(),{version_id:"v1",title:"Justificatif renommé"});
    documentTitle="Justificatif renommé";
    return route.fulfill({json:{id:"doc",version_id:"v1",title:documentTitle}});
   }
   if(p==="/vault/versions/v1/review")return route.fulfill({json:{readable_sections:2,missing_fields:[],ai_status:"not_requested",findings:[]}});
   if(p==="/vault/versions/v1/download-link")return route.fulfill({json:{url:"/vault/test#ticket"}});
   if(p==="/vault/versions/v1/download"){
    assert.equal(route.request().headers()["x-vault-ticket"],"ticket");
    return route.fulfill({contentType:"application/pdf",body:Buffer.from("%PDF-1.4\nQA")});
   }
   if(p==="/suppliers/discover"){
    assert.equal(route.request().postDataJSON().city,"Casablanca");
    assert.equal(route.request().postDataJSON().category,"Switch réseau");
    return route.fulfill({json:[{name:"Fournisseur QA",city:"Casablanca",evidence:"Site de test",source_url:"https://supplier.example/catalogue",source_title:"Catalogue QA"}]});
   }
   if(p==="/suppliers"){
    if(route.request().method()==="POST"){
     assert.equal(route.request().postDataJSON().email,"supplier@example.invalid");
     supplierSaved=true;
     return route.fulfill({json:{id:"supplier-qa"}});
    }
    return route.fulfill({json:supplierSaved?[{id:"supplier-qa",name:"Fournisseur QA",contact_id:"contact-qa"}]:[]});
   }
   if(p==="/notifications")return route.fulfill({json:[]});
   if(p==="/preferences")return route.fulfill({json:{expiry:{enabled:true,language:"fr"}}});
   if(p==="/rooms/room-test/official-forms")return route.fulfill({json:[]});
   if(p==="/rooms"){
    if(route.request().method()==="GET"){
     assert.equal(url.searchParams.get("reference"),row.reference);
     assert.equal(url.searchParams.get("lot"),"0");
     return route.fulfill({json:opened ? currentRoom() : null});
    }
    assert.ok(followed, "a direct start first saves the tender");
    opened++;
    return route.fulfill({json:currentRoom()});
   }
   if(p==="/rooms/room-test/items/identification/document-review"){
    assert.deepEqual(route.request().postDataJSON(), {version_id:"v1",language:ar?"ar":"fr"});
    return route.fulfill({json:{ai_status:"reviewed",facts:[{field:"expiry_date",value:"2026-12-10",locator:"p. 2",quote:"Date d’expiration : 10/12/2026"}],
      checks:[{field:"expiry_date",state:"mismatch",expected:"2026-12-15",observed:"2026-12-10"}]}});
   }
   if(p==="/rooms/room-test/items/identification"){
    const body=route.request().postDataJSON();
    assert.equal(body.document_version_id,"v1");
    assert.equal(body.confirmation,"reviewed");
    proofLinked=true;
    return route.fulfill({json:{}});
   }
   if(p==="/rooms/room-test/pricing/lines"){complete=true; return route.fulfill({json:{}});}
   if(p==="/rooms/room-test/submission"){
    if(route.request().method()==="POST"){
     const event=route.request().postDataJSON();
     assert.equal(event.revision,tracking.length);
     tracking=[{...event,revision:tracking.length+1,created_at:"2026-12-01T13:00:00Z"},...tracking];
    }
    return route.fulfill({json:{available:true,history:tracking}});
   }
   if(p==="/rooms/room-test/proposal/technical/evidence-check")return route.fulfill({json:{claims:["15 techniciens"],sources:[],linked_proofs:[]}});
   if(p==="/rooms/room-test/proposal/technical"){
    const request=route.request().postDataJSON();
    assert.equal(request.revision,section?.revision??0);
    section={section:"technical",content:request.content,revision:request.revision+1,approved_at:request.approve?fixed:null};
    return route.fulfill({json:section});
   }
   if(p==="/rooms/room-test/approve"){assert.ok(complete && proofLinked && section?.approved_at);approved=true;return route.fulfill({json:{}});}
   if(p==="/rooms/room-test/export"){
    assert.ok(approved);
    return route.fulfill({status:200,contentType:"application/zip",body:Buffer.from("PK")});
   }
   if(p==="/rooms/room-test")return route.fulfill({json:currentRoom()});
   return route.fulfill({status:404,json:{detail:"Unknown route"}});
  });
  const page=await ctx.newPage();
  const shot=async name=>{
   if(!root) return;
   await page.evaluate(()=>window.scrollTo({top:0,behavior:"instant"}));
   await page.screenshot({path:path.join(root,name+".png"),fullPage:true});
  };
  const faults=[];page.on("pageerror",err=>faults.push(err.message));
  await page.goto(origin+"/preparation?view=vault");
  await page.locator('input[name=title]').fill("Justificatif QA");
  await page.locator('input[name=issuer]').fill("QA");
  await page.locator('input[name=issue_date]').fill("2026-11-28");
  await page.locator('input[name=expiry_date]').fill(fixed);
  await page.locator('input[type=file]').first().setInputFiles({name:"qa.pdf",mimeType:"application/pdf",buffer:Buffer.from("%PDF-1.4\nQA")});
  await page.getByRole("button",{name:ar?"إيداع الوثيقة":"Déposer la pièce"}).click();
  await page.getByText("Justificatif QA",{exact:true}).waitFor();
  await page.getByText(ar?"إدارة الوثيقة":"Gérer la pièce",{exact:true}).click();
  await page.getByRole("button",{name:ar?"معاينة PDF":"Aperçu PDF"}).click();
  await page.locator("iframe").first().waitFor();
  await page.getByRole("button",{name:ar?"أغلق المعاينة":"Fermer l’aperçu"}).click();
  await page.getByRole("button",{name:ar?"تعديل بيانات الوثيقة":"Modifier les informations",exact:true}).click();
  const metadataForm=page.locator("form").filter({has:page.getByRole("button",{name:ar?"احفظ التعديلات":"Enregistrer les modifications",exact:true})});
  assert.equal(await metadataForm.locator('input[type=file]').count(),0);
  await metadataForm.locator('input[name=title]').fill("Justificatif renommé");
  await metadataForm.getByRole("button",{name:ar?"احفظ التعديلات":"Enregistrer les modifications",exact:true}).click();
  await page.getByText("Justificatif renommé",{exact:true}).waitFor();
  await page.getByRole("button",{name:ar?"افحص الوثيقة":"Contrôler le document",exact:true}).click();
  await page.getByText(ar?"2 مقاطع قابلة للقراءة":"2 passages lisibles",{exact:true}).waitFor();
  assert.equal(await page.locator("main").evaluate(element=>element.closest("[dir]").dir),ar?"rtl":"ltr");
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
  await page.goto(origin+"/preparation?reference=TEST-UI%2F2026");
  await page.getByRole("button",{name:ar?"ابدأ التحضير":"Démarrer la préparation",exact:true}).click();
  const steps=page.getByRole("navigation",{name:ar?"مراحل التحضير":"Étapes de préparation",exact:true});
  await steps.waitFor();
  assert.equal(await steps.getByRole("button").count(),6);
  await page.getByRole("heading",{name:ar?"نظرة عامة":"Vue d’ensemble"}).waitFor();
  if(!ar){
   await shot("01-overview");
   await page.setViewportSize({width:390,height:844});
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390);
   await shot("07-mobile-390");
   await page.setViewportSize({width,height:1000});
  }
  await steps.getByRole("button",{name:ar?"الملف الإداري":"Dossier administratif",exact:true}).click();
  if(!ar) await shot("02-administrative");
  await page.getByRole("button",{name:/Fiche d’identité/}).click();
  const vaultSearch=page.getByRole("searchbox",{name:ar?"ابحث في الخزنة":"Rechercher dans le coffre-fort"});
  await vaultSearch.fill("renommé");
  assert.equal(await page.locator("select[name=doc] option").count(),2);
  await page.locator("select[name=doc]").selectOption("v1");
  await page.getByRole("button",{name:ar?"قارن الوثيقة مع المتطلب بالذكاء الاصطناعي":"Comparer la pièce avec l’exigence (IA)"}).click();
  await page.getByText(ar?"رُصد اختلاف":"Écart détecté",{exact:true}).waitFor();
  await page.getByText(/Date d.expiration : 10\/12\/2026/).waitFor();
  if(!ar) await shot("03-vault-selector");
  await page.locator("select[name=confirmation]").selectOption("reviewed");
  await page.getByRole("button",{name:ar?"حفظ هذه الوثيقة":"Enregistrer cette pièce"}).click();
  await page.getByText(ar?"حُفظت الوثيقة وسجلت شركتك مراجعتها.":"Pièce enregistrée et marquée comme vérifiée par votre entreprise.",{exact:true}).waitFor();
  await page.getByRole("button",{name:ar?"نماذج Word":"Modèles Word",exact:true}).click();
  await page.getByText(ar?"إنشاء بطاقة تعريف الشركة":"Créer une fiche d’identité",{exact:true}).waitFor();
  await steps.getByRole("button",{name:ar?"العرض التقني":"Proposition technique",exact:true}).click();
  const editor=page.getByRole("textbox",{name:ar?"نص العرض":"Texte de la proposition"});
  await editor.fill(ar?"يصف هذا القسم الموارد المؤكدة للتنفيذ.":"Notre équipe affectera les moyens décrits dans les justificatifs validés.");
  await page.getByRole("button",{name:ar?"حفظ المسودة":"Enregistrer le brouillon"}).click();
  await page.getByText(ar?"المسودة محفوظة":"Brouillon enregistré",{exact:true}).waitFor();
  await shot(ar?"08-arabic-rtl":"04-technical");
  page.once("dialog",dialog=>dialog.accept());
  await page.getByRole("button",{name:ar?"اعتماد بعد المراجعة":"Approuver après relecture"}).click();
  await page.getByText(ar?"نسخة راجعتها الشركة":"Version relue par l’entreprise",{exact:true}).waitFor();
  const review=steps.getByRole("button",{name:ar?"المراجعة النهائية":"Contrôle final",exact:true});
  await review.click();
  const approve=page.getByRole("button",{name:ar?"اعتماد التحضير":"Approuver la préparation",exact:true});
  assert.ok(await approve.isDisabled());
  await page.getByRole("button",{name:ar?"استكمل الكميات والأسعار ونسب الضريبة":"Chiffrage incomplet.",exact:true}).click();
  for(const [key,value] of Object.entries({number:"1",description:"QA",quantity:"2",price:"100",vat:"20"})){
   await page.locator("input[name="+key+"]").fill(value);
  }
  await page.getByRole("button",{name:ar?"حفظ السطر":"Enregistrer la ligne",exact:true}).click();
  await page.getByText(ar?"تم تنفيذ الإجراء.":"Action terminée.",{exact:true}).waitFor();
  if(!ar) await shot("05-financial");
  await review.click();
  page.once("dialog",dialog=>dialog.accept());
  await approve.click();
  const exportPack=page.getByRole("button",{name:ar?"تنزيل ملف ZIP":"Télécharger le ZIP",exact:true});
  await exportPack.waitFor();
  if(!ar) await shot("06-final-review");
  const downloaded=page.waitForEvent("download");
  await exportPack.click();
  assert.equal((await downloaded).suggestedFilename(),"dossier-a-verifier.zip");
  await page.reload();
  await review.click();
  await exportPack.waitFor();
  assert.equal(opened,1,"an existing room must resume with no new POST");
  await steps.getByRole("button",{name:ar?"تتبّع الإيداع":"Suivi du dépôt",exact:true}).click();
  await page.locator('select[name=status]').selectOption("submitted");
  await page.locator('input[name=date]').fill("2026-12-01");
  await page.locator('input[name=reference]').fill("PORTAIL-QA");
  await page.getByRole("button",{name:ar?"احفظ الحالة المصرّح بها":"Enregistrer l’état déclaré"}).click();
  await page.getByText(ar?"تم حفظ التتبّع.":"Suivi enregistré.",{exact:true}).waitFor();
  assert.equal(tracking[0].status,"submitted");
  await shot(ar?"submission-rtl":"submission-fr");
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
  if(!ar){
   await page.goto(origin+"/preparation?reference=TEST-UI%2F2026&section=devis");
   await page.getByRole("button",{name:"Chercher sur le web",exact:true}).click();
   assert.equal(supplierSaved,false);
   await page.locator("input[name=category]").fill("Switch réseau");
   await page.getByRole("button",{name:"Rechercher des fournisseurs",exact:true}).click();
   await page.getByRole("link",{name:/Catalogue QA/}).waitFor();
   await page.getByRole("button",{name:"Retenir ce fournisseur",exact:true}).click();
   await page.getByLabel("E-mail professionnel vérifié sur le site").fill("supplier@example.invalid");
   await page.getByRole("button",{name:"Ajouter le contact vérifié",exact:true}).click();
   await page.getByRole("button",{name:"Ajouté au répertoire",exact:true}).waitFor();
   assert.ok(supplierSaved);
  }
  assert.deepEqual(faults,[]);
  await ctx.close();
  console.log("PASS", ar?"AR RTL (390px)":"FR (1440px)", "vault preview and upload, dossier, proposal, pricing, approval, ZIP and submission tracking");
 }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
