// Shared RevisionDesk translation configuration and service client logic.
using System;
using System.IO;
using System.Xml.Linq;
using System.Linq;
using System.Collections.Generic;
using System.Text;
using System.Net;
using System.Web.Script.Serialization;

namespace RevisionDesk {
public static class Preferences {
 public static string OverridePath;
 public static string FileName {
  get { return OverridePath ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "RevisionDesk", "preferences.xml"); }
 }
 public static XElement Read(){
  var settings=File.Exists(FileName)?XElement.Load(FileName):new XElement("preferences");
  if(String.IsNullOrWhiteSpace((string)settings.Attribute("baiduId"))){
   settings.SetAttributeValue("baiduId",(string)settings.Attribute("baiduLlmId"));
   settings.SetAttributeValue("baiduSecret",(string)settings.Attribute("baiduLlmSecret"));
  }
  return settings;
 }
 public static void Write(XElement settings){ Files.Atomic(FileName, path => settings.Save(path)); }
}
public static class Files {
 public static void Atomic(string file,Action<string> write){
  Directory.CreateDirectory(Path.GetDirectoryName(file));
  string tmp=file+"."+Guid.NewGuid().ToString("N")+".tmp";
  try{write(tmp);if(File.Exists(file))File.Replace(tmp,file,null);else File.Move(tmp,file);}finally{if(File.Exists(tmp))File.Delete(tmp);}
 }
 public static List<string> EnglishChunks(string text,int limit=480){
  var chunks=new List<string>();string rest=text.Trim();
  while(rest.Length>0){int n=0,bytes=0,last=0;
   while(n<rest.Length){int len=Char.IsSurrogatePair(rest,n)?2:1;int size=Encoding.UTF8.GetByteCount(rest.Substring(n,len));if(bytes+size>limit)break;bytes+=size;n+=len;if(Char.IsWhiteSpace(rest[n-1])||".!?;".Contains(rest[n-1]))last=n;}
   if(n<rest.Length&&last>0)n=last;
   chunks.Add(rest.Substring(0,n));rest=rest.Substring(n);
  }return chunks;
 }
 public static string Translate(string text,string from="en",string to="zh-CN"){
  var config=Preferences.Read();if((string)config.Attribute("provider")=="libre")return Desk.LibreTranslate(config,text,from,to);
  var provider=(string)config.Attribute("provider");if(ModelTranslation.Supported(provider))return ModelTranslation.Translate(config,provider,text,from,to);
  if(provider=="youdao"||provider=="baidu"||provider=="baiduLlm"||provider=="baiduLlmApi")return DomesticTranslation.Translate(config,provider,text,from,to);
  if(provider=="aliyun"||provider=="aliyunPro")return AliyunTranslation.Translate(config,text,from,to,provider);
  var result=new List<string>();
  foreach(string piece in EnglishChunks(text)){
   var req=(HttpWebRequest)WebRequest.Create("https://api.mymemory.translated.net/get?langpair="+Uri.EscapeDataString(from+"|"+to)+"&q="+Uri.EscapeDataString(piece.Trim()));
   req.Timeout=18000;req.ReadWriteTimeout=18000; req.UserAgent="RevisionDesk/1.0";
   using(var response=req.GetResponse())using(var r=new StreamReader(response.GetResponseStream(),Encoding.UTF8)){
    var j=new JavaScriptSerializer().Deserialize<Dictionary<string,object>>(r.ReadToEnd());
    if(Convert.ToString(j["responseStatus"])!="200")throw new IOException("翻译服务返回："+Convert.ToString(j["responseDetails"]));
    string translated=Convert.ToString(((Dictionary<string,object>)j["responseData"])["translatedText"]);
    if(String.IsNullOrWhiteSpace(translated))throw new IOException("服务未返回译文。");result.Add(WebUtility.HtmlDecode(translated));
   }
  }return String.Join("",result);
 }
}
public static class Desk {
 public static string LibreTranslate(XElement config,string text,string from,string to){
  string endpoint=((string)config.Attribute("endpoint")??"").TrimEnd('/');
  Uri uri;if(!Uri.TryCreate(endpoint,UriKind.Absolute,out uri)||(uri.Scheme!="http"&&uri.Scheme!="https"))throw new IOException("请在设置中填写 LibreTranslate 服务地址。");
  if(!endpoint.EndsWith("/translate",StringComparison.OrdinalIgnoreCase))endpoint+="/translate";
  var json=new JavaScriptSerializer();
  var data=new Dictionary<string,string>{{"q",text},{"source",from=="zh-CN"?"zh":from},{"target",to=="zh-CN"?"zh":to},{"format","text"}};
  var key=(string)config.Attribute("key");if(!String.IsNullOrWhiteSpace(key))data["api_key"]=key;
  var req=(HttpWebRequest)WebRequest.Create(endpoint);req.Method="POST";req.ContentType="application/json";req.Timeout=18000;req.ReadWriteTimeout=18000;
  byte[] payload=Encoding.UTF8.GetBytes(json.Serialize(data));req.ContentLength=payload.Length;
  using(var output=req.GetRequestStream())output.Write(payload,0,payload.Length);
  using(var response=req.GetResponse())using(var reader=new StreamReader(response.GetResponseStream(),Encoding.UTF8)){
   var result=json.Deserialize<Dictionary<string,object>>(reader.ReadToEnd());object value;
   if(!result.TryGetValue("translatedText",out value)||String.IsNullOrWhiteSpace(Convert.ToString(value)))throw new IOException("翻译服务未返回译文。");
   return Convert.ToString(value);
  }
 }
}
}
