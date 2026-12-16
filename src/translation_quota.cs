using System;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;
using System.Xml.Linq;

namespace RevisionDesk {
public static class TranslationQuota {
 public static string OverridePath;
 public sealed class Meter {
  public string Provider,Period;
  public long Limit,Used,Remaining;
  public DateTime? Renewal;
 }
 static string Pathname {get{return OverridePath??Path.Combine(Path.GetDirectoryName(Preferences.FileName),"translation-usage.xml");}}
 static readonly CultureInfo Invariant=CultureInfo.InvariantCulture;
 public static long Characters(string text){
  long count=0;
  for(int index=0;index<text.Length;index++,count++)if(Char.IsSurrogatePair(text,index))index++;
  return count;
 }
 public static bool Tracked(string provider){return provider=="baidu"||provider=="youdao"||provider=="aliyun"||(provider=="baiduLlm"||provider=="baiduLlmApi")||provider=="aliyunPro";}
 public static long TrialCharacters(decimal yuan){return (long)Math.Floor(Math.Max(0,yuan)*1000000m/48m);}
 public static string Name(string provider){
  switch(provider){case "baidu":return "百度";case "youdao":return "有道";case "aliyun":return "阿里云通用";case "baiduLlm":return "百度大模型";case "baiduLlmApi":return "百度大模型 · API Key";case "youdaoPro":return "有道子曰 Pro";case "youdaoLite":return "有道子曰 Lite";case "qwen-mt-plus":case "qwen-mt-flash":case "qwen-mt-lite":return provider;case "aliyunPro":return "阿里云专业";case "libre":return "LibreTranslate";default:return "MyMemory";}
 }
 public static string CredentialsProvider(string provider){if(provider=="aliyunPro")return "aliyun";
  if(provider=="baiduLlm")return "baidu";
  if(provider=="youdaoPro"||provider=="youdaoLite")return "youdao";
  if(provider.StartsWith("qwen-",StringComparison.Ordinal))return "qwen";
  return provider;}
 public static bool KeyOnly(string provider){return provider=="baiduLlmApi"||CredentialsProvider(provider)=="qwen";}
 public static string MeterProvider(string provider){return provider=="baiduLlmApi"?"baiduLlm":provider;}
 public static bool IsTrial(string provider){return provider=="youdao"||MeterProvider(provider)=="baiduLlm";}
 public static string Billing(string provider){
  switch(provider){
   case "baiduLlm":return "一次性测试额度 · 超出 ¥49/百万字符";
   case "aliyun":return "每月免费额度 · 超出 ¥50/百万字符";
   case "aliyunPro":return "每月免费额度 · 超出 ¥60/百万字符";
   default:return "";
  }
 }
 static string Account(XElement config,string provider){
  using(var sha=SHA256.Create()){
   byte[] digest=sha.ComputeHash(Encoding.UTF8.GetBytes((string)config.Attribute((MeterProvider(provider)=="baiduLlm"?"baidu":CredentialsProvider(provider))+"Id")??""));
   return BitConverter.ToString(digest).Replace("-","");
  }
 }
 static long Limit(XElement config,string provider){
  if(provider=="baidu"){
   int tier=(int?)config.Attribute("baiduTier")??0;
   return tier==2?2000000:tier==1?1000000:50000;
  }
  if(provider=="aliyun"||provider=="aliyunPro"||MeterProvider(provider)=="baiduLlm")return 1000000;
  decimal trial=(decimal?)config.Attribute("youdaoTrial")??50m;
  return TrialCharacters(trial);
 }
 static DateTime Cst(DateTimeOffset utc){return utc.ToOffset(TimeSpan.FromHours(8)).DateTime;}
 static string Period(string provider,DateTimeOffset utc){return IsTrial(provider)?"trial":Cst(utc).ToString("yyyy-MM",Invariant);}
 static TResult Locked<TResult>(Func<XElement,TResult> read){
  using(var mutex=new Mutex(false,@"Local\RevisionDeskTranslationQuota")){
   try{if(!mutex.WaitOne(4000))throw new IOException("暂时无法读取翻译额度，请重试。");}
   catch(AbandonedMutexException){}
   try{
    var root=File.Exists(Pathname)?XElement.Load(Pathname):new XElement("usage");
    return read(root);
   }finally{mutex.ReleaseMutex();}
  }
 }
 static XElement Entry(XElement root,XElement config,string provider,string period){
  var account=Account(config,provider);
  provider=MeterProvider(provider);
  return root.Elements("meter").FirstOrDefault(row=>(string)row.Attribute("provider")==provider&&(string)row.Attribute("account")==account&&(string)row.Attribute("period")==period);
 }
 static Meter Summarize(XElement root,XElement config,string provider,DateTimeOffset now){
  string period=Period(provider,now);
  var entry=Entry(root,config,provider,period);
  long limit=Limit(config,provider),used=Math.Max(0,(long?)((entry??new XElement("meter")).Attribute("used"))??0);
  var clock=Cst(now);
  return new Meter{Provider=provider,Period=period,Limit=limit,Used=used,Remaining=Math.Max(0,limit-used),Renewal=IsTrial(provider)?(DateTime?)null:new DateTime(clock.Year,clock.Month,1).AddMonths(1)};
 }
 public static Meter Snapshot(XElement config,string provider,DateTimeOffset now){return Locked(root=>Summarize(root,config,provider,now));}
 static void Put(XElement root,XElement config,string provider,string period,long used){
  var row=Entry(root,config,provider,period);
  if(row==null){row=new XElement("meter",new XAttribute("provider",MeterProvider(provider)),new XAttribute("account",Account(config,provider)),new XAttribute("period",period));root.Add(row);}
  row.SetAttributeValue("used",used);
  Files.Atomic(Pathname,path=>root.Save(path,SaveOptions.DisableFormatting));
 }
 static IOException LimitError(Meter meter,long chars){
  return new IOException(Name(meter.Provider)+"本地估计还剩 "+meter.Remaining.ToString("N0")+" 字符，本次需约 "+chars.ToString("N0")+"。已暂停提交，可打开「额度」校准或切换引擎。");
 }
 public static void Check(XElement config,string provider,long chars){
  var meter=Snapshot(config,provider,DateTimeOffset.UtcNow);
  if(chars>meter.Remaining)throw LimitError(meter,chars);
 }
 public static void Send(XElement config,string provider,long chars,DateTimeOffset now){
  Locked(root=>{
   var meter=Summarize(root,config,provider,now);
   if(chars>meter.Remaining)throw LimitError(meter,chars);
   Put(root,config,provider,meter.Period,meter.Used+chars);return true;
  });
 }
 public static void Release(XElement config,string provider,long chars,DateTimeOffset sent){
  Locked(root=>{
   var meter=Summarize(root,config,provider,sent);
   Put(root,config,provider,meter.Period,Math.Max(0,meter.Used-chars));return true;
  });
 }
 public static void Calibrate(XElement config,string provider,long remaining,DateTimeOffset now){
  Locked(root=>{
   var meter=Summarize(root,config,provider,now);
   if(remaining<0||remaining>meter.Limit)throw new IOException("剩余额度需在 0 至 "+meter.Limit.ToString("N0")+" 字符之间。若有道体验金更多，请先在设置中修改初始金额。");
   Put(root,config,provider,meter.Period,meter.Limit-remaining);return true;
  });
 }
}

}
