const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require(process.env.SOU9NA_QA_PLAYWRIGHT);
const base = process.env.CAPMARCHES_UI_URL || "http://127.0.0.1:3036";
const output = process.env.CAPMARCHES_UI_SHOTS || "output/capmarches-ui-review";
const dataDir = process.env.CAPMARCHES_UI_FIXTURE || "server-logs/lot-source-audit";
const fixture = name => JSON.parse(fs.readFileSync(path.join(dataDir,name),"utf8").replace(/^\uFEFF/,""));
const feed = fixture("feed.json");
const detail = fixture("detail.json");
feed.company.nom = "Entreprise de démonstration · Atlas Réseaux & Maintenance";
feed.init_status = "ready";
feed.opportunities = feed.opportunities.map(offer=>({...offer,saved:true,status:"study"}));
feed.digest = {top_matchs:[{reference:detail.opportunity.id,objet:detail.opportunity.card_title}]};
detail.analysis.actions=detail.analysis.actions.filter(action=>action.status!=="verify");
detail.analysis.points_to_verify=[];
const reference = encodeURIComponent(detail.opportunity.id);
const routeDetail = "/offres?reference="+reference;
const pdf = fs.readFileSync(path.join(dataDir,"RC.pdf"));
fs.mkdirSync(output,{recursive:true});

async function noOverflow(page, label) {
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1), "Horizontal overflow · "+label);
}

(async()=>{
  const browser = await chromium.launch({headless:true});
  try {
    for(const [lang,width,height] of [["fr",1366,600],["ar",390,844]]) {
      const ar = lang==="ar";
      const ctx = await browser.newContext({viewport:{width,height}});
      await ctx.addInitScript(language=>{
        localStorage.setItem("sou9na_auth",JSON.stringify({role:"entreprise",token:"ui-fixture"}));
        localStorage.setItem("sou9na-lang",language);
      },lang);
      let dashboardMode="ready";
      let detailMode="ready";
      let alertsMode="ready";
      let supplierMode="ready";
      let pendingPage;
      let digestChannels={channel_email:true,channel_whatsapp:false};
      let accountPhone="+212600000001";
      await ctx.route("**/api/**",async route=>{
        const name=new URL(route.request().url()).pathname;
        const reply=data=>route.fulfill({json:data});
        if(name==="/api/dashboard"){
          if(pendingPage?.resource===name) await pendingPage.gate;
          if(dashboardMode==="slow") await new Promise(resolve=>setTimeout(resolve,1800));
          return reply(dashboardMode==="empty"?{...feed,opportunities:[],digest:{top_matchs:[]}}:feed);
        }
        if(name==="/api/opportunity-detail"){
          if(pendingPage?.resource===name) await pendingPage.gate;
          if(detailMode==="slow") await new Promise(resolve=>setTimeout(resolve,1800));
          if(detailMode==="error") return route.fulfill({status:503,json:{detail:"Fixture unavailable"}});
          return reply(detail);
        }
        if(name==="/api/opportunity-archive") return route.fulfill({contentType:"application/pdf",body:pdf});
        if(name==="/api/account/digest-channels") {
          digestChannels=route.request().postDataJSON();
          return reply(digestChannels);
        }
        if(name==="/api/account/credentials") {
          const input=route.request().postDataJSON();
          assert.equal(input.current_password,"test-current-password");
          accountPhone=input.phone;
          digestChannels={...digestChannels,channel_whatsapp:false};
          return reply({sign_in_required:false});
        }
        if(name==="/api/account/email/request") return reply({email:route.request().postDataJSON().email});
        if(name==="/api/profile") return reply({name:feed.company.nom,sectors:[],regions:[],keywords:[],size:"pme",
          email:"demo@example.invalid",phone:accountPhone,...digestChannels,
          budget_min:null,budget_max:null,max_guarantee:null,certifications:[],qualification:null,experience_years:null});
        if(name==="/api/sectors" || name==="/api/profile/documents") return reply([]);
        if(name.endsWith("/capabilities")) return reply({enabled:true});
        if(name.endsWith("/overview")) return reply({room_count:0,document_attention_count:0,rooms:[],documents:[],upcoming_tasks:[]});
        if(name.endsWith("/vault")) return reply({types:[{code:"cnss",label_fr:"Attestation CNSS",label_ar:"شهادة الضمان الاجتماعي"}],
          documents:[{id:"specimen",version_id:"v1",title:"Attestation de régularité CNSS",filename:"SPECIMEN_CNSS.pdf",
            document_type:"cnss",status:"valid",scan_status:"clean",expiry_date:"2027-06-01"}]});
        if(name.endsWith("/suppliers")) return reply(supplierMode==="empty"?[]:[{id:"supplier-demo",name:"Fournisseur de démonstration",email:"demo@example.invalid"}]);
        if(name.endsWith("/notifications") && alertsMode==="error") return route.fulfill({status:503,json:{detail:"Fixture unavailable"}});
        if(name.endsWith("/notifications")) return reply([]);
        if(name.endsWith("/preferences")) return reply({deadline:{enabled:true,language:lang}});
        if(name.endsWith("/rooms")) return reply(null);
        if(name==="/api/tender-analysis") return reply({analysis:null,stale:false});
        return route.fulfill({status:404,json:{detail:"Outside fixture"}});
      });
      const page=await ctx.newPage();
      const faults=[];
      page.on("pageerror",error=>faults.push(error.message));
      const shot=async name=>{
        await page.evaluate(()=>window.scrollTo({top:0,behavior:"instant"}));
        await page.screenshot({path:path.join(output,lang+"-"+name+".png")});
      };
      await page.goto(base+"/dashboard");
      const card=page.locator("article").filter({hasText:detail.opportunity.source_ref}).first();
      const analysis=card.getByRole("button",{name: ar ? /التحليل/ : /Voir l.analyse/});
      await analysis.waitFor();
      const sidebar=page.locator("[data-company-sidebar]");
      if(!ar) {
        assert.equal(await sidebar.evaluate(el=>getComputedStyle(el).position),"fixed");
        await page.evaluate(()=>window.scrollTo(0,400));
        assert.equal(Math.round((await sidebar.boundingBox()).y),0);
        const last=sidebar.getByRole("link",{name:"Paramètres",exact:true});
        await last.focus();
        assert(await last.evaluate(el=>{const r=el.getBoundingClientRect();return r.left>=0 && r.bottom<=innerHeight+1;}));
      } else {
        const menu=sidebar.locator("nav");
        await menu.getByRole("link",{name:"تذكيرات الملفات",exact:true}).waitFor();
        assert(await menu.evaluate(el=>{const r=el.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+1;}));
        await page.evaluate(()=>window.scrollTo(0,400));
        assert.equal(Math.round((await sidebar.boundingBox()).y),0);
      }
      assert.equal(await sidebar.locator("nav").count(),1);
      assert.equal(await sidebar.locator("nav").getByRole("link").count()+await sidebar.locator("nav").getByRole("button").count(),9);
      await noOverflow(page,"dashboard "+lang);
      const headerStyle = locator => locator.evaluate(element=>{
        const surface=getComputedStyle(element);
        const heading=getComputedStyle(element.querySelector("h1"));
        return [surface.backgroundColor,surface.borderRadius,surface.paddingInlineStart,heading.fontFamily,heading.fontSize,heading.fontWeight,heading.color];
      });
      const sharedHeader = await headerStyle(page.locator("main [data-workspace-header]"));
      await shot("dashboard");
      await analysis.click();
      const dialog=page.getByRole("dialog");
      await dialog.waitFor();
      await shot("analysis-decision");
      await dialog.getByRole("button",{name:ar?"المخاطر وخطوات التحضير":"Risques et préparation"}).click();
      await dialog.locator(".plan-panel:not(.plan-pending)").first().waitFor();
      assert.equal(await dialog.locator('.plan-panel[data-tone="check"]').count(),0);
      await shot("analysis-risks");
      await dialog.getByRole("button",{name:ar?"مقارنة الحصص":"Comparer les lots"}).click();
      assert.equal(await dialog.getByRole("button",{name:ar?"مقارنة الحصص":"Comparer les lots"}).getAttribute("aria-pressed"),"true");
      await page.keyboard.press("Escape");
      await dialog.waitFor({state:"hidden"});
      assert(await analysis.evaluate(el=>document.activeElement===el),"Focus returns to analysis trigger");

      const destinations=[
        ["/offres","catalog"], ["/dashboard?section=dossiers","saved"], ["/dashboard?section=profile","profile"],
        ["/dashboard?section=alerts","digest"], ["/dashboard?section=settings","settings"], [routeDetail,"dossier"],
        ["/source?reference="+reference+"&filename=RC.pdf&page=4","source"],
        ["/preparation?view=vault","vault"], ["/preparation?view=suppliers","suppliers"],
        ["/preparation?view=alerts","reminders"], ["/preparation?reference="+reference+"&lot=2","prep-entry"],
      ];
      for(const [url,name] of destinations) {
        if(name==="settings") await sidebar.getByRole("link",{name:ar?"الإعدادات":"Paramètres",exact:true}).click();
        else await page.goto(base+url);
        const ws=page.locator("[data-company-workspace]");
        await ws.waitFor();
        await ws.locator("main h1").first().waitFor();
        if(name==="catalog") await page.locator("article").first().waitFor();
        if(name==="dossier") {
          await page.locator("#decision").waitFor();
          await page.locator('nav a[href="#documents"]').click();
          await page.locator("#documents").waitFor();
          assert(!(await page.locator("#decision").isVisible()));
          await page.goBack();
          await page.locator("#decision").waitFor();
        }
        if(name==="source") await page.locator("iframe.source-preview").waitFor();
        if(name==="profile") {
          const activity=page.getByRole("button",{name:ar?"النشاط والتأهيلات":"Activité et qualifications",exact:true});
          await activity.click();
          assert.equal(await activity.getAttribute("aria-pressed"),"true");
          assert(!(await page.locator("#profile-identity").isVisible()));
          assert(await page.locator("#profile-activity").isVisible());
        }
        if(name==="settings") {
          await page.locator('input[autocomplete="new-password"]').first().waitFor();
          assert.equal(await sidebar.getByRole("link",{name:ar?"الإعدادات":"Paramètres",exact:true}).getAttribute("aria-current"),"page");
          assert.equal(await page.locator('input[type="email"]').count(),1);
          assert.equal(await page.locator('input[type="tel"]').inputValue(),"+212600000001");
          const phone=page.locator("form").filter({has:page.locator('input[type="tel"]')});
          await phone.locator('input[type="tel"]').fill("+212600000003");
          await phone.locator('input[type="password"]').fill("test-current-password");
          await phone.getByRole("button",{name:ar?"احفظ الرقم":"Enregistrer le numéro"}).click();
          await page.getByText(ar?"تم حفظ الرقم.":"Numéro enregistré.",{exact:true}).waitFor();
          assert.equal(await phone.locator('input[type="tel"]').inputValue(),"+212600000003");
          const email=page.locator("form").filter({has:page.locator('input[type="email"]')});
          await email.locator('input[type="email"]').fill("new@example.invalid");
          await email.locator('input[type="password"]').fill("test-current-password");
          await email.getByRole("button",{name:ar?"أرسل رمز التأكيد":"Envoyer un code de confirmation"}).click();
          await page.locator('input[autocomplete="one-time-code"]').waitFor();
        }
        if(name==="digest") {
          const whatsapp=page.getByRole("checkbox",{name:/WhatsApp/});
          await whatsapp.check();
          await page.getByRole("button",{name:ar?"احفظ القنوات":"Enregistrer les canaux",exact:true}).click();
          await page.getByText(ar?"تم حفظ التفضيلات.":"Préférences enregistrées.",{exact:true}).waitFor();
          await page.reload();
          await whatsapp.waitFor();
          assert(await whatsapp.isChecked(),"Delivery preference persisted");
        }
        if(name==="vault") {
          await page.getByText("Attestation de régularité CNSS",{exact:true}).waitFor();
          assert.equal(await page.getByRole("button",{name:ar?"تعديل بيانات الوثيقة":"Modifier les informations"}).count(),0);
          await page.locator('a[href$="#company-evidence"]').click();
          await page.locator("#company-evidence").waitFor();
          await page.goto(base+url);
          await page.getByText("Attestation de régularité CNSS",{exact:true}).waitFor();
        }
        if(name==="suppliers") await page.getByText("Fournisseur de démonstration",{exact:true}).waitFor();
        if(name==="saved" || name==="digest") {
          const score=ws.locator("main bdi").filter({hasText:/^\d+\/100$/}).first();
          await score.waitFor();
          assert.equal(await score.evaluate(el=>getComputedStyle(el).whiteSpace),"nowrap");
        }
        if(name==="prep-entry") await page.getByRole("button",{name:ar?"ابدأ التحضير":"Démarrer la préparation",exact:true}).waitFor();
        if(name==="reminders") await page.getByRole("heading",{name:ar?"تفضيلات التذكيرات":"Préférences de rappels"}).waitFor();
        if(name!=="dossier" && name!=="prep-entry"){
          const pageHeader=ws.locator("main [data-workspace-header]");
          assert.equal(await pageHeader.count(),1);
          assert.deepEqual(await headerStyle(pageHeader),sharedHeader, "Shared visual theme · "+name);
        }
        await noOverflow(page,name+" "+lang);
        if(!ar) {
          const side=await sidebar.boundingBox();
          assert(side && Math.abs(side.x)<=1 && side.y===0,"Sidebar drift on "+name);
        }
        await shot(name);
      }
      supplierMode="empty";
      await page.goto(base+"/preparation?view=suppliers");
      await page.getByText(ar?"دليل المورّدين فارغ":"Votre annuaire est vide",{exact:true}).waitFor();
      await shot("suppliers-empty");
      supplierMode="ready";

      for (const [url,resource,name] of [
        ["/offres","/api/dashboard","catalog-loading"],
        [routeDetail,"/api/opportunity-detail","dossier-loading"],
        ["/preparation?reference="+reference+"&lot=2","/api/opportunity-detail","preparation-loading"],
      ]) {
        let release;
        const gate=new Promise(resolve=>{release=resolve;});
        pendingPage={resource,gate};
        try {
          await page.goto(base+url);
          const main=page.locator('main[data-loading="true"]');
          const loader=main.getByRole("status");
          await loader.waitFor();
          const [content,indicator]=await Promise.all([main.boundingBox(),loader.boundingBox()]);
          assert(content && indicator);
          assert(Math.abs(content.y+content.height/2-indicator.y-indicator.height/2)<3,"Loading state vertically centered");
          assert(Math.abs(content.x+content.width/2-indicator.x-indicator.width/2)<3,"Loading state horizontally centered");
          await sidebar.waitFor();
          await shot(name);
        } finally {
          pendingPage=undefined;
          release();
        }
      }
      dashboardMode="slow";
      await page.goto(base+"/dashboard?section=alerts");
      await page.getByText(ar?"جارٍ تحميل الملخص…":"Chargement de la synthèse…",{exact:true}).waitFor();
      assert.equal(await page.getByText(ar?"جارٍ تحميل الفرص…":"Chargement des opportunités…",{exact:true}).count(),0);
      await shot("digest-loading");
      dashboardMode="empty";
      await page.goto(base+"/offres");
      await page.getByRole("heading",{level:1}).waitFor();
      assert.equal(await page.locator("article").count(),0);
      detailMode="error";
      await page.goto(base+routeDetail);
      const retry=page.getByRole("button",{name:ar?"إعادة المحاولة":"Réessayer",exact:true});
      await retry.waitFor();
      await shot("dossier-error");
      detailMode="ready";
      await retry.click();
      await page.locator("#decision").waitFor();
      alertsMode="error";
      await page.goto(base+"/preparation?view=alerts");
      const reloadAlerts=page.getByRole("button",{name:ar?"إعادة المحاولة":"Réessayer",exact:true});
      await reloadAlerts.waitFor();
      alertsMode="ready";
      await reloadAlerts.click();
      await page.getByRole("heading",{name:ar?"تفضيلات التذكيرات":"Préférences de rappels"}).waitFor();
      assert.deepEqual(faults,[]);
      console.log("PASS company routes and loading/error recovery",lang,width,height);
      await ctx.close();
    }

    const guest=await browser.newPage({viewport:{width:390,height:844}});
    await guest.route("**/api/**",route=>{
      const resource=new URL(route.request().url()).pathname;
      if(resource==="/api/onboarding/ui-fixture") return route.fulfill({json:{lang:"ar",email:"demo@example.invalid",
        prefill:{company_name:"Entreprise de démonstration",sector:"it",keywords:[],size:"pme",whatsapp:""}}});
      return route.fulfill({json:[]});
    });
    for(const [url,name] of [["/","landing"],["/login","login"],["/onboarding","onboarding-missing-invitation"],["/onboarding?token=ui-fixture","onboarding-form-rtl"]]) {
      await guest.goto(base+url);
      await guest.locator("h1").first().waitFor();
      await noOverflow(guest,name);
      await guest.screenshot({path:path.join(output,name+".png")});
    }
    await guest.close();

    const admin=await browser.newPage({viewport:{width:390,height:844}});
    await admin.addInitScript(()=>localStorage.setItem("sou9na_auth",JSON.stringify({role:"admin",token:"ui-fixture"})));
    await admin.route("**/api/**",async route=>{
      const name=new URL(route.request().url()).pathname;
      if(name==="/api/tenders") return route.fulfill({json:{items:[],total:0,offset:0,limit:30}});
      if(name==="/api/admin/waitlist") return route.fulfill({json:{rows:[],sectors:[],counts:{pending:0,invited:0,active:0,rejected:0}}});
      return route.fulfill({status:503,json:{detail:"Fixture unavailable"}});
    });
    for(const [url,name] of [["/admin","admin"],["/admin/attente","admin-waitlist"],["/admin/tenders","admin-tenders"]]){
      await admin.goto(base+url);
      await admin.locator("h1").first().waitFor();
      await noOverflow(admin,name);
      await admin.screenshot({path:path.join(output,name+".png")});
    }
    console.log("PASS landing, login, onboarding missing-invitation, administration, waitlist and tenders at 390px");
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
