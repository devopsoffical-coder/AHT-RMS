export default function App() {
  return (
    <main className="shell">
      <aside className="sidebar">
        <div className="brand"><span className="brand-mark">A</span><div><strong>AHT RMS</strong><small>Returns Management</small></div></div>
        <nav>
          <a className="active" href="#">لوحة التحكم</a>
          <a href="#">طلبات المرتجعات</a>
          <a href="#">فحص المرتجعات</a>
          <a href="#">أرصدة العملاء</a>
          <a href="#">مرتجعات الموردين</a>
          <a href="#">الأصناف وسياسة الاستهلاك</a>
          <a href="#">المخزون</a>
          <a href="#">التقارير</a>
          <a href="#">الإعدادات</a>
        </nav>
        <div className="offline"><i /> يعمل محلياً — Offline</div>
      </aside>
      <section className="workspace">
        <header><div><span className="eyebrow">نظام إدارة المرتجعات</span><h1>لوحة التحكم</h1></div><div className="header-meta"><span>السبت، 19 ديسمبر 2026</span><b>المسؤول</b></div></header>
        <section className="welcome"><div><span className="eyebrow">AHT RETURNS MANAGEMENT</span><h2>إدارة المرتجعات بوضوح وتحكم كامل</h2><p>تابع طلبات المرتجعات والفحص والمبالغ المستحقة وأرصدة العملاء من مكان واحد.</p></div><div className="welcome-icon">↩</div></section>
        <div className="section-title"><h3>نظرة عامة</h3><span>ملخص تشغيلي — سيتم ربطه ببيانات PostgreSQL</span></div>
        <div className="stats">
          <article><span>طلبات مرتجعات جديدة</span><strong>—</strong><small>بانتظار التسجيل الفعلي</small></article>
          <article><span>طلبات تحت الفحص</span><strong>—</strong><small>بانتظار ربط دورة الفحص</small></article>
          <article><span>مستحقات العملاء</span><strong>—</strong><small>تُحسب من المرتجعات المعتمدة</small></article>
          <article><span>أرصدة العملاء</span><strong>—</strong><small>من دفتر حركات الرصيد</small></article>
        </div>
        <div className="section-title"><h3>الإجراءات السريعة</h3></div>
        <div className="quick-actions"><button>＋ استلام طلب مرتجع</button><button>⌕ فحص طلب مرتجع</button><button>⇄ تسوية رصيد عميل</button></div>
        <footer>© AHT — Ali Hany Technology <span>نسخة محلية مستقلة</span></footer>
      </section>
    </main>
  );
}
