from __future__ import annotations

import json


def ecommerce_files() -> list[dict[str, str]]:
    package = {
        "name": "vietshop-marketplace",
        "private": True,
        "version": "1.0.0",
        "type": "module",
        "scripts": {
            "dev": "vite",
            "build": "tsc -b && vite build",
            "test": "vitest run",
        },
        "dependencies": {
            "react": "^19.0.0",
            "react-dom": "^19.0.0",
        },
        "devDependencies": {
            "@testing-library/react": "^16.1.0",
            "@types/react": "^19.0.0",
            "@types/react-dom": "^19.0.0",
            "@vitejs/plugin-react": "^4.3.4",
            "jsdom": "^25.0.1",
            "typescript": "~5.7.2",
            "vite": "^6.0.5",
            "vitest": "^2.1.8",
        },
    }
    return [
        {"path": "package.json", "content": json.dumps(package, ensure_ascii=False, indent=2)},
        {"path": "index.html", "content": """<!doctype html>
<html lang="vi"><head><meta charset="UTF-8" /><meta name="viewport" content="width=device-width,initial-scale=1.0" /><meta name="description" content="VietShop marketplace demo" /><title>VietShop</title></head>
<body><div id="root"></div><script type="module" src="/src/main.tsx"></script></body></html>
"""},
        {"path": "tsconfig.json", "content": """{
  "compilerOptions": {
    "target": "ES2022", "useDefineForClassFields": true, "lib": ["ES2022","DOM","DOM.Iterable"],
    "allowJs": false, "skipLibCheck": true, "esModuleInterop": true,
    "allowSyntheticDefaultImports": true, "strict": true, "forceConsistentCasingInFileNames": true,
    "module": "ESNext", "moduleResolution": "Bundler", "resolveJsonModule": true,
    "isolatedModules": true, "noEmit": true, "jsx": "react-jsx"
  },
  "include": ["src"], "references": []
}
"""},
        {"path": "vite.config.ts", "content": """import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({ plugins: [react()], test: { environment: "jsdom" } });
"""},
        {"path": "src/types.ts", "content": """export type OrderStatus = "PENDING" | "CONFIRMED" | "SHIPPING" | "COMPLETED" | "CANCELLED";
export type Category = "Điện tử" | "Thời trang" | "Nhà cửa" | "Sức khỏe";
export interface Variant { id: string; name: string; priceDelta: number; stock: number }
export interface Product { id: number; name: string; category: Category; shopId: number; price: number; originalPrice: number; rating: number; sold: number; stock: number; freeShipping: boolean; colors: string[]; variants: Variant[]; description: string }
export interface Shop { id: number; name: string; rating: number; response: string; location: string }
export interface CartItem { productId: number; variantId: string; quantity: number }
export interface Order { id: string; items: CartItem[]; total: number; createdAt: string; status: OrderStatus }
export interface Voucher { code: string; kind: "percent" | "fixed"; value: number; minimum: number }
"""},
        {"path": "src/data.ts", "content": """import type { Category, Product, Shop, Voucher } from "./types";
export const categories: Category[] = ["Điện tử","Thời trang","Nhà cửa","Sức khỏe"];
export const shops: Shop[] = [
  {id:1,name:"Viet Home",rating:4.9,response:"Trong 1 giờ",location:"Hà Nội"},
  {id:2,name:"Saigon Style",rating:4.8,response:"Trong 30 phút",location:"TP.HCM"},
  {id:3,name:"An Lành",rating:4.7,response:"Trong 2 giờ",location:"Đà Nẵng"}
];
const names = [
  ["Tai nghe không dây Mini","Điện tử"],["Bàn phím cơ Aurora","Điện tử"],["Loa Bluetooth Compact","Điện tử"],
  ["Áo thun Essentials","Thời trang"],["Túi vải Everyday","Thời trang"],["Giày canvas Classic","Thời trang"],
  ["Đèn bàn đọc sách","Nhà cửa"],["Bình thủy tinh Nordic","Nhà cửa"],["Hộp sắp xếp đa năng","Nhà cửa"],
  ["Bộ massage mini","Sức khỏe"],["Bình nước thể thao","Sức khỏe"],["Gối ngủ công thái học","Sức khỏe"]
] as const;
export const products: Product[] = names.map(([name,category],index)=>({
  id:index+1,name,category,shopId:index%3+1,price:99000+index*43000,originalPrice:149000+index*47000,
  rating:4.5+(index%5)/10,sold:100+index*137,stock:index===2?0:7+index%9,freeShipping:index%3===0,
  colors:["#f97316","#2b7fff","#22a06b"],description:`${name} là sản phẩm demo được chọn lọc, mô tả rõ ràng, kiểm soát tồn kho và giao hàng theo chính sách của VietShop.`,
  variants:[
    {id:`${index+1}-standard`,name:"Tiêu chuẩn",priceDelta:0,stock:index===2?0:6},
    {id:`${index+1}-plus`,name:"Phiên bản Plus",priceDelta:39000,stock:index===2?0:3}
  ]
}));
export const vouchers: Voucher[] = [
  {code:"VIET10",kind:"percent",value:10,minimum:300000},
  {code:"GIAM30",kind:"fixed",value:30000,minimum:200000}
];
"""},
        {"path": "src/commerce.ts", "content": """import type { CartItem, Order, OrderStatus, Product, Voucher } from "./types";
export const money=(value:number)=>new Intl.NumberFormat("vi-VN",{style:"currency",currency:"VND",maximumFractionDigits:0}).format(value);
export function unitPrice(product:Product,variantId:string){return product.price+(product.variants.find(v=>v.id===variantId)?.priceDelta??0)}
export function cartSubtotal(cart:CartItem[],products:Product[]){return cart.reduce((sum,item)=>{const p=products.find(x=>x.id===item.productId);return sum+(p?unitPrice(p,item.variantId)*item.quantity:0)},0)}
export function validateStock(item:CartItem,product:Product){const variant=product.variants.find(v=>v.id===item.variantId);return item.quantity>0&&item.quantity<=Math.min(product.stock,variant?.stock??product.stock)}
export function applyVoucher(subtotal:number,voucher?:Voucher){if(!voucher||subtotal<voucher.minimum)return 0;return Math.min(subtotal,voucher.kind==="percent"?Math.round(subtotal*voucher.value/100):voucher.value)}
export function shippingFee(subtotal:number,freeShipping=false){return subtotal===0||subtotal>=500000||freeShipping?0:30000}
export function orderTotal(subtotal:number,discount:number,shipping:number){return Math.max(0,subtotal-discount+shipping)}
export function canCancel(status:OrderStatus){return status==="PENDING"||status==="CONFIRMED"}
export function cancelOrder(order:Order):Order{if(!canCancel(order.status))throw new Error("Chỉ có thể hủy đơn PENDING hoặc CONFIRMED.");return {...order,status:"CANCELLED"}}
export function filterProducts(products:Product[],query:string,category:string,sort:string,minimum=0,maximum=Infinity){const normalized=query.trim().toLowerCase();return products.filter(p=>(!normalized||p.name.toLowerCase().includes(normalized))&&(!category||p.category===category)&&p.price>=minimum&&p.price<=maximum).sort((a,b)=>sort==="price-asc"?a.price-b.price:sort==="price-desc"?b.price-a.price:sort==="rating"?b.rating-a.rating:b.sold-a.sold)}
"""},
        {"path": "src/commerce.test.ts", "content": """import { describe, expect, it } from "vitest";
import { products, vouchers } from "./data";
import { applyVoucher, cancelOrder, cartSubtotal, filterProducts, orderTotal, shippingFee, validateStock } from "./commerce";
describe("VietShop commerce rules",()=>{
  it("calculates cart totals",()=>expect(cartSubtotal([{productId:1,variantId:"1-standard",quantity:2}],products)).toBe(products[0].price*2));
  it("applies one voucher only after minimum",()=>expect(applyVoucher(500000,vouchers[0])).toBe(50000));
  it("blocks invalid stock quantity",()=>expect(validateStock({productId:1,variantId:"1-standard",quantity:99},products[0])).toBe(false));
  it("waives shipping at configured threshold",()=>expect(shippingFee(600000)).toBe(0));
  it("keeps totals consistent",()=>expect(orderTotal(500000,50000,0)).toBe(450000));
  it("filters and sorts products",()=>expect(filterProducts(products,"tai nghe","", "price-asc")[0].id).toBe(1));
  it("cancels pending order only",()=>{const order={id:"VS1",items:[],total:1,createdAt:"now",status:"PENDING" as const};expect(cancelOrder(order).status).toBe("CANCELLED");expect(()=>cancelOrder({...order,status:"SHIPPING"})).toThrow()});
});
"""},
        {"path": "src/main.tsx", "content": """import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./App.css";
ReactDOM.createRoot(document.getElementById("root")!).render(<React.StrictMode><App/></React.StrictMode>);
"""},
        {"path": "src/App.tsx", "content": """import { useMemo, useState } from "react";
import { categories, products, shops, vouchers } from "./data";
import { applyVoucher, canCancel, cancelOrder, cartSubtotal, filterProducts, money, orderTotal, shippingFee, unitPrice, validateStock } from "./commerce";
import type { CartItem, Order, Product } from "./types";
const read=<T,>(key:string,fallback:T):T=>{try{return JSON.parse(localStorage.getItem(key)||"null")??fallback}catch{return fallback}};
const persist=(key:string,value:unknown)=>localStorage.setItem(key,JSON.stringify(value));
export default function App(){
 const [query,setQuery]=useState(""),[category,setCategory]=useState(""),[sort,setSort]=useState("popular");
 const [cart,setCart]=useState<CartItem[]>(()=>read("vietshop-cart",[])),[wishlist,setWishlist]=useState<number[]>(()=>read("vietshop-wishlist",[]));
 const [orders,setOrders]=useState<Order[]>(()=>read("vietshop-orders",[])),[selected,setSelected]=useState<Product|null>(null);
 const [variant,setVariant]=useState(""),[voucherCode,setVoucherCode]=useState(""),[checkout,setCheckout]=useState(false),[page,setPage]=useState("home");
 const shown=useMemo(()=>filterProducts(products,query,category,sort),[query,category,sort]);
 const subtotal=cartSubtotal(cart,products),voucher=vouchers.find(v=>v.code===voucherCode.toUpperCase()),discount=applyVoucher(subtotal,voucher);
 const free=cart.every(i=>products.find(p=>p.id===i.productId)?.freeShipping),shipping=shippingFee(subtotal,free),total=orderTotal(subtotal,discount,shipping);
 function updateCart(next:CartItem[]){setCart(next);persist("vietshop-cart",next)}
 function add(product:Product){if(product.stock<1)return;const id=variant||product.variants[0].id;const existing=cart.find(x=>x.productId===product.id&&x.variantId===id);const next=existing?cart.map(x=>x===existing?{...x,quantity:x.quantity+1}:x):[...cart,{productId:product.id,variantId:id,quantity:1}];if(validateStock(next.find(x=>x.productId===product.id&&x.variantId===id)!,product))updateCart(next)}
 function submitOrder(event:React.FormEvent<HTMLFormElement>){event.preventDefault();if(!cart.length)return;const next:Order={id:`VS${Date.now()}`,items:cart,total,createdAt:new Date().toLocaleString("vi-VN"),status:"PENDING"};const list=[next,...orders];setOrders(list);persist("vietshop-orders",list);updateCart([]);setCheckout(false);setPage("orders")}
 function wish(id:number){const next=wishlist.includes(id)?wishlist.filter(x=>x!==id):[...wishlist,id];setWishlist(next);persist("vietshop-wishlist",next)}
 function changeOrder(order:Order){if(!canCancel(order.status))return;const list=orders.map(x=>x.id===order.id?cancelOrder(order):x);setOrders(list);persist("vietshop-orders",list)}
 return <div className="app">
  <div className="top">Hotline 1900 1234 <span>VietShop Demo · Không phát sinh thanh toán thật</span></div>
  <header><button className="brand" onClick={()=>setPage("home")}>V<span>iet</span>Shop</button><div className="search"><input aria-label="Tìm sản phẩm" value={query} onChange={e=>setQuery(e.target.value)} placeholder="Bạn muốn mua gì hôm nay?"/><button onClick={()=>setPage("home")}>Tìm</button></div><nav><button onClick={()=>setPage("wishlist")}>Yêu thích ({wishlist.length})</button><button onClick={()=>setPage("cart")}>Giỏ hàng ({cart.reduce((a,b)=>a+b.quantity,0)})</button><button onClick={()=>setPage("orders")}>Đơn hàng</button></nav></header>
  {page==="home"&&<><section className="hero"><div><small>MUA SẮM THÔNG MINH</small><h1>Deal hay mỗi ngày,<br/>chọn theo cách của bạn.</h1><p>Marketplace demo độc lập, sở hữu giao diện và dữ liệu mẫu của VietShop.</p><button onClick={()=>document.getElementById("catalog")?.scrollIntoView({behavior:"smooth"})}>Khám phá sản phẩm</button></div><div className="hero-art"><b>FLASH SALE</b><strong>−50%</strong><span>12 sản phẩm · 3 cửa hàng</span></div></section>
  <section className="category-row">{categories.map(c=><button key={c} className={category===c?"active":""} onClick={()=>setCategory(category===c?"":c)}>{c}</button>)}</section>
  <section className="catalog" id="catalog"><div className="catalog-head"><div><small>DÀNH RIÊNG CHO BẠN</small><h2>Sản phẩm nổi bật</h2></div><select aria-label="Sắp xếp" value={sort} onChange={e=>setSort(e.target.value)}><option value="popular">Phổ biến</option><option value="rating">Đánh giá cao</option><option value="price-asc">Giá tăng dần</option><option value="price-desc">Giá giảm dần</option></select></div>
  <div className="product-grid">{shown.map(p=><article className="product-card" key={p.id}><button className="product-image" onClick={()=>{setSelected(p);setVariant(p.variants[0].id)}} style={{background:`linear-gradient(145deg,${p.colors[0]},${p.colors[1]})`}}><span>{p.category}</span><b>{p.name.slice(0,1)}</b></button><div className="product-body"><div className="shop-name">{shops.find(s=>s.id===p.shopId)?.name}</div><h3>{p.name}</h3><div className="rating">★ {p.rating.toFixed(1)} <span>Đã bán {p.sold}</span></div><div className="price">{money(p.price)} <del>{money(p.originalPrice)}</del></div><div className="badges">{p.freeShipping&&<i>Freeship</i>}{p.stock===0&&<i className="out">Hết hàng</i>}</div><div className="card-actions"><button onClick={()=>wish(p.id)} aria-label="Yêu thích">{wishlist.includes(p.id)?"♥":"♡"}</button><button disabled={!p.stock} onClick={()=>{setVariant(p.variants[0].id);add(p)}}>+ Giỏ hàng</button></div></div></article>)}</div></section></>}
  {(page==="cart"||page==="wishlist"||page==="orders")&&<main className="account-page"><button className="back" onClick={()=>setPage("home")}>← Tiếp tục mua sắm</button><h1>{page==="cart"?"Giỏ hàng":page==="wishlist"?"Sản phẩm yêu thích":"Đơn hàng của bạn"}</h1>
   {page==="cart"&&<div className="checkout-grid"><section className="cart-list">{cart.length?cart.map((item,index)=>{const p=products.find(x=>x.id===item.productId)!;return <article key={index}><span className="thumb" style={{background:p.colors[0]}}>{p.name.slice(0,1)}</span><div><b>{p.name}</b><small>{p.variants.find(v=>v.id===item.variantId)?.name}</small><strong>{money(unitPrice(p,item.variantId))}</strong></div><input aria-label="Số lượng" type="number" min="1" max={p.stock} value={item.quantity} onChange={e=>{const q=Number(e.target.value);const next=cart.map((x,i)=>i===index?{...x,quantity:q}:x);if(validateStock(next[index],p))updateCart(next)}}/><button onClick={()=>updateCart(cart.filter((_,i)=>i!==index))}>Xóa</button></article>}):<div className="empty">Giỏ hàng trống.</div>}</section><aside className="summary"><h2>Tổng đơn</h2><p><span>Tạm tính</span><b>{money(subtotal)}</b></p><p><span>Voucher</span><b>−{money(discount)}</b></p><p><span>Vận chuyển</span><b>{money(shipping)}</b></p><input aria-label="Mã voucher" value={voucherCode} onChange={e=>setVoucherCode(e.target.value)} placeholder="VIET10 hoặc GIAM30"/><small>{voucher&&subtotal<voucher.minimum?`Đơn tối thiểu ${money(voucher.minimum)}`:"Tối đa một voucher cho mỗi đơn"}</small><h3>{money(total)}</h3><button disabled={!cart.length} onClick={()=>setCheckout(true)}>Tiến hành checkout</button></aside></div>}
   {page==="wishlist"&&<div className="product-grid">{products.filter(p=>wishlist.includes(p.id)).map(p=><article className="product-card" key={p.id}><div className="product-image simple" style={{background:p.colors[0]}}><b>{p.name.slice(0,1)}</b></div><div className="product-body"><h3>{p.name}</h3><div className="price">{money(p.price)}</div><button onClick={()=>wish(p.id)}>Bỏ yêu thích</button></div></article>)}{!wishlist.length&&<div className="empty">Chưa có sản phẩm yêu thích.</div>}</div>}
   {page==="orders"&&<div className="orders">{orders.length?orders.map(order=><article key={order.id}><div><h3>{order.id}</h3><small>{order.createdAt} · {order.items.length} sản phẩm</small></div><strong>{money(order.total)}</strong><span className={"status "+order.status}>{order.status}</span><button disabled={!canCancel(order.status)} onClick={()=>changeOrder(order)}>Hủy đơn</button></article>):<div className="empty">Bạn chưa có đơn hàng.</div>}</div>}
  </main>}
  {selected&&<div className="modal"><div className="modal-card"><button className="close" onClick={()=>setSelected(null)}>×</button><div className="detail-image" style={{background:`linear-gradient(145deg,${selected.colors[0]},${selected.colors[1]})`}}><b>{selected.name.slice(0,1)}</b></div><div className="detail"><small>{selected.category}</small><h2>{selected.name}</h2><div className="rating">★ {selected.rating.toFixed(1)} · {selected.sold} đã bán</div><p>{selected.description}</p><div className="variants">{selected.variants.map(v=><button key={v.id} className={variant===v.id?"active":""} onClick={()=>setVariant(v.id)}>{v.name}</button>)}</div><div className="price">{money(unitPrice(selected,variant||selected.variants[0].id))}</div><small>Còn {selected.stock} sản phẩm · {selected.freeShipping?"Miễn phí vận chuyển":"Phí vận chuyển tính theo đơn"}</small><button disabled={!selected.stock} onClick={()=>add(selected)}>Thêm vào giỏ hàng</button></div></div></div>}
  {checkout&&<div className="modal"><form className="checkout-form" onSubmit={submitOrder}><button type="button" className="close" onClick={()=>setCheckout(false)}>×</button><small>CHECKOUT DEMO · KHÔNG THANH TOÁN THẬT</small><h2>Thông tin nhận hàng</h2><label>Họ tên<input required name="name" placeholder="Nguyễn Văn An"/></label><label>Số điện thoại<input required pattern="[0-9+ ]{9,15}" name="phone" placeholder="0901234567"/></label><label>Địa chỉ<input required name="address" placeholder="Số nhà, đường, quận/huyện, tỉnh"/></label><label>Phương thức giao hàng<select required><option>Tiêu chuẩn — 2–4 ngày</option><option>Nhanh — 1–2 ngày</option></select></label><label>Thanh toán mô phỏng<select required><option>COD</option><option>Chuyển khoản giả lập</option></select></label><label>Ghi chú<textarea placeholder="Giao giờ hành chính"/></label><p>Tổng thanh toán: <b>{money(total)}</b></p><button>Đặt đơn demo</button></form></div>}
  <footer><b>VietShop</b><span>Website marketplace MVP · Demo checkout · Không gửi email/SMS hoặc thu tiền thật</span></footer>
 </div>
}
"""},
        {"path": "src/App.css", "content": """@import url('https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@400;500;600;700;800&display=swap');
:root{font-family:"Be Vietnam Pro",sans-serif;color:#17212b;background:#f5f7fa;font-synthesis:none}*{box-sizing:border-box}body{margin:0}button,input,select,textarea{font:inherit}button{cursor:pointer}.top{display:flex;justify-content:space-between;padding:8px max(24px,calc((100vw - 1260px)/2));background:#17212b;color:#cdd7df;font-size:12px}.top span{color:#ffb27a}header{position:sticky;top:0;z-index:5;display:flex;align-items:center;gap:22px;padding:18px max(24px,calc((100vw - 1260px)/2));background:#fff;box-shadow:0 4px 18px #14213d12}.brand{border:0;background:none;color:#ff5b20;font-size:28px;font-weight:800}.brand span{color:#17212b}.search{display:flex;flex:1;height:44px}.search input{min-width:0;flex:1;padding:0 15px;border:1px solid #dce1e7;border-right:0;border-radius:10px 0 0 10px;outline:none}.search button,.hero button,.summary>button,.checkout-form>button,.detail>button{border:0;border-radius:0 10px 10px 0;background:#ff5b20;color:#fff;font-weight:700;padding:0 22px}nav{display:flex;gap:8px}nav button,.back{border:1px solid #dce3e9;border-radius:9px;background:#fff;color:#405365;padding:10px 12px;font-weight:600}.hero{display:grid;grid-template-columns:1.25fr .75fr;min-height:420px;padding:60px max(24px,calc((100vw - 1120px)/2));background:linear-gradient(115deg,#fff4ec,#fff 50%,#ffe2cf)}.hero h1{font-size:48px;line-height:1.08;margin:15px 0;color:#17212b}.hero p{max-width:580px;color:#607081;line-height:1.8}.hero button{height:48px;border-radius:10px;margin-top:15px}.hero-art{position:relative;display:flex;flex-direction:column;align-items:center;justify-content:center;border-radius:36px;background:linear-gradient(145deg,#ff6b2c,#f04418);color:#fff;box-shadow:0 24px 65px #ff5b203d;transform:rotate(2deg)}.hero-art b{font-size:18px;letter-spacing:3px}.hero-art strong{font-size:92px;line-height:1.15}.hero-art span{padding:8px 12px;border-radius:99px;background:#ffffff2b}.category-row{display:flex;gap:12px;max-width:1200px;margin:28px auto;padding:0 24px}.category-row button,.variants button{flex:1;padding:14px;border:1px solid #dce2e8;border-radius:12px;background:#fff;color:#465869}.category-row .active,.variants .active{border-color:#ff5b20;background:#fff1e9;color:#e94e18;font-weight:700}.catalog,.account-page{max-width:1200px;margin:auto;padding:24px}.catalog-head{display:flex;justify-content:space-between;align-items:end}.catalog-head small,.detail small{color:#ff5b20;font-weight:700;letter-spacing:1.5px}.catalog-head h2{font-size:30px;margin:7px 0 20px}.catalog-head select{padding:10px;border:1px solid #dce2e8;border-radius:9px;background:#fff}.product-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}.product-card{overflow:hidden;border:1px solid #e4e8ec;border-radius:14px;background:#fff;box-shadow:0 8px 26px #22334a0b}.product-image{display:grid;place-items:center;position:relative;width:100%;height:190px;border:0}.product-image b,.detail-image b{display:grid;place-items:center;width:88px;height:88px;border-radius:24px;background:#ffffff45;color:#fff;font-size:42px;box-shadow:inset 0 0 0 1px #ffffff80}.product-image span{position:absolute;left:12px;top:12px;padding:5px 8px;border-radius:7px;background:#fff;color:#263646;font-size:10px}.product-body{padding:14px}.shop-name{color:#81909d;font-size:11px}.product-body h3{height:42px;margin:8px 0;font-size:14px}.rating{color:#e8a20c;font-size:12px}.rating span{color:#8895a2;margin-left:7px}.price{margin:10px 0;color:#ed541b;font-size:18px;font-weight:800}.price del{margin-left:5px;color:#9ca8b2;font-size:11px;font-weight:400}.badges{height:23px}.badges i{margin-right:5px;padding:4px 6px;border-radius:5px;background:#e4f8ee;color:#16875c;font-size:10px;font-style:normal}.badges .out{background:#ffe9eb;color:#c84954}.card-actions{display:flex;gap:8px}.card-actions button,.product-body>button{padding:9px 12px;border:1px solid #e0e5e9;border-radius:8px;background:#fff;color:#445664}.card-actions button:last-child{flex:1;background:#ff5b20;border-color:#ff5b20;color:#fff}.card-actions button:disabled{opacity:.45}.account-page h1{margin:14px 0 24px}.checkout-grid{display:grid;grid-template-columns:1fr 340px;gap:20px}.cart-list article{display:flex;align-items:center;gap:14px;padding:15px;margin-bottom:9px;border:1px solid #e1e5e9;border-radius:12px;background:#fff}.thumb{display:grid;place-items:center;width:70px;height:70px;border-radius:12px;color:#fff;font-size:28px}.cart-list article>div{min-width:0;flex:1}.cart-list b,.cart-list small,.cart-list strong{display:block}.cart-list small{margin:5px 0;color:#7d8c97}.cart-list input{width:58px;padding:7px;border:1px solid #d9dfe4;border-radius:6px}.cart-list article>button{border:0;background:none;color:#c94c55}.summary{align-self:start;padding:20px;border:1px solid #e0e5e9;border-radius:14px;background:#fff}.summary p{display:flex;justify-content:space-between}.summary input{width:100%;padding:10px;border:1px solid #dce1e6;border-radius:8px}.summary small{display:block;margin-top:6px;color:#7f8c98}.summary h3{color:#ee551c;font-size:24px}.summary>button,.checkout-form>button{width:100%;height:46px;border-radius:9px}.summary>button:disabled{opacity:.5}.orders article{display:flex;align-items:center;gap:18px;padding:16px;margin-bottom:9px;border:1px solid #e1e6ea;border-radius:12px;background:#fff}.orders article>div{flex:1}.orders h3{margin:0}.orders small{color:#748492}.status{padding:6px 9px;border-radius:99px;background:#fff1d9;color:#a76b08;font-size:11px}.status.CANCELLED{background:#ffe8eb;color:#c34752}.orders button{padding:8px 10px;border:1px solid #d9e0e5;border-radius:7px;background:#fff}.orders button:disabled{opacity:.45}.empty{grid-column:1/-1;padding:50px;text-align:center;color:#758594;background:#fff;border:1px dashed #d8e0e6;border-radius:12px}.modal{position:fixed;inset:0;z-index:20;display:grid;place-items:center;padding:24px;background:#14212dcc;backdrop-filter:blur(5px)}.modal-card{position:relative;display:grid;grid-template-columns:1fr 1fr;width:min(800px,100%);overflow:hidden;border-radius:18px;background:#fff;box-shadow:0 30px 90px #0005}.close{position:absolute;right:14px;top:12px;z-index:2;border:0;background:#fff;border-radius:50%;font-size:24px}.detail-image{display:grid;place-items:center;min-height:440px}.detail{padding:35px}.detail p{color:#5e6f7e;line-height:1.7}.variants{display:flex;gap:7px}.variants button{flex:none}.detail>button{width:100%;height:48px;margin-top:14px;border-radius:9px}.checkout-form{position:relative;width:min(540px,100%);padding:30px;border-radius:18px;background:#fff}.checkout-form label{display:block;margin:12px 0;color:#5f6f7d;font-size:12px}.checkout-form input,.checkout-form select,.checkout-form textarea{display:block;width:100%;margin-top:6px;padding:10px;border:1px solid #dce2e7;border-radius:8px}.checkout-form textarea{min-height:74px}.checkout-form>small{color:#ee5a21;font-weight:800}.simple{height:160px}.simple b{margin:auto}footer{display:flex;justify-content:space-between;gap:20px;margin-top:50px;padding:24px max(24px,calc((100vw - 1200px)/2));background:#17212b;color:#aebbc5;font-size:12px}footer b{color:#ff6e34}@media(max-width:900px){header{flex-wrap:wrap}.search{order:3;flex-basis:100%}.hero{grid-template-columns:1fr}.hero-art{min-height:260px;margin-top:30px}.product-grid{grid-template-columns:repeat(2,1fr)}.checkout-grid{grid-template-columns:1fr}.modal-card{grid-template-columns:1fr}.detail-image{min-height:230px}}@media(max-width:560px){.top span,nav button:first-child{display:none}.top{justify-content:center}.hero{padding:35px 20px}.hero h1{font-size:37px}.hero-art strong{font-size:70px}.category-row{overflow:auto}.category-row button{min-width:120px}.catalog{padding:16px}.product-grid{grid-template-columns:1fr 1fr;gap:9px}.product-image{height:150px}.product-body{padding:10px}.card-actions{flex-direction:column}.account-page{padding:16px}.cart-list article{align-items:flex-start;flex-wrap:wrap}.orders article{align-items:flex-start;flex-wrap:wrap}footer{flex-direction:column}}
"""},
        {"path": "README.md", "content": """# VietShop
MVP marketplace React/TypeScript/Vite do AVCO tạo.

## Chạy
```bash
npm install
npm run dev
npm test
npm run build
```

## Phạm vi
- 12 sản phẩm, 4 danh mục, 3 shop, biến thể và tồn kho.
- Tìm kiếm, lọc và sắp xếp.
- Giỏ hàng, wishlist, voucher, phí vận chuyển và localStorage.
- Checkout demo, lịch sử đơn và hủy đơn PENDING/CONFIRMED.
- Không thanh toán thật, gửi email/SMS hay gọi API payment.
"""},
    ]
